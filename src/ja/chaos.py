"""Chaos/soak harness (Bit 26): prove the fill machinery survives the
machine misbehaving — browser killed mid-fill, network dropped, app
restarted, duplicate triggers, hanging AI, locked/corrupt database,
disk full — and that 50 forms back-to-back stay bounded in time and
memory. Everything runs on throwaway folders with a fictional
candidate; nothing touches real candidate data, no browser is needed
for the deterministic subset, and no answer is ever submitted.

Run the longer soak on the candidate's own machine with:
    ja forms chaos --soak 50
"""

import errno
import json
import os
import sqlite3
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from . import downloads, fillsession, hosts, interact, screening
from .db import reading, transaction

URL = "https://boards.example.com/jobs/1/apply"
ANSWERS = {"Email": "alex@example.com", "First name": "Alex"}


def _folder(root, name):
    folder = Path(root) / name
    folder.mkdir(parents=True)
    with transaction(folder, create=True):
        pass
    return folder


def _age(folder, app, **fields):
    with transaction(folder) as connection:
        for name, value in fields.items():
            connection.execute(
                f"UPDATE fill_sessions SET {name} = ? WHERE app_id = ?",
                (value, app))


def _past(seconds=60):
    return (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat()


def _browser_killed(root):
    folder = _folder(root, "killed")
    fillsession.start(folder, "APP-1", URL, answers=ANSWERS)
    fillsession.wait_for_candidate(folder, "APP-1", "signin", url=URL)
    assert fillsession.claim(folder, "APP-1", owner="tab-1")
    # the browser dies: no heartbeat, the lease lapses
    _age(folder, "APP-1", claim_until=_past())
    assert fillsession.reap(folder) >= 1
    session = fillsession.get(folder, "APP-1")
    assert session["state"] == "waiting-login", session["state"]
    assert session["answers"] == ANSWERS
    assert fillsession.claim(folder, "APP-1", owner="tab-2")
    return "lease freed, answers intact, new tab claimed the same session"


def _duplicate_triggers(root):
    folder = _folder(root, "dup")
    fillsession.start(folder, "APP-1", URL, answers=ANSWERS)
    fillsession.wait_for_candidate(folder, "APP-1", "signin", url=URL)
    barrier = threading.Barrier(20)

    def trigger(n):
        barrier.wait(timeout=10)
        return fillsession.claim(folder, "APP-1", owner=f"tab-{n}")

    with ThreadPoolExecutor(max_workers=20) as pool:
        tokens = [t for t in pool.map(trigger, range(20)) if t]
    assert len(tokens) == 1, f"{len(tokens)} claims won"
    return "20 simultaneous resume triggers, exactly one claim won"


def _app_restart(root):
    folder = _folder(root, "restart")
    fillsession.start(folder, "APP-1", URL, answers=ANSWERS)
    fillsession.wait_for_candidate(folder, "APP-1", "two_factor", url=URL)
    # a restart is a fresh read of durable state: nothing in memory counts
    waiting = fillsession.waiting(folder)
    assert [s["app_id"] for s in waiting] == ["APP-1"]
    assert waiting[0]["answers"] == ANSWERS
    assert waiting[0]["gate_kind"] == "two_factor"
    return "parked session and answers survive a restart read"


def _network_drop(root):
    # navigation: transient drops retry bounded, then park plainly
    class Page:
        def __init__(self, failures):
            self.failures, self.calls = failures, 0

        def goto(self, url, **_kw):
            self.calls += 1
            if self.calls <= self.failures:
                raise RuntimeError("net::ERR_CONNECTION_RESET")
            return "ok"

    page = Page(2)
    assert interact.goto_resilient(page, URL, sleep=lambda _s: None) == "ok"
    assert page.calls == 3
    dead = Page(99)
    try:
        interact.goto_resilient(dead, URL, sleep=lambda _s: None)
        raise AssertionError("dead network did not park")
    except Exception as error:  # noqa: BLE001 - any plain park is the point
        assert dead.calls == 3, dead.calls
        assert "connection" in str(error).lower() or "answers are kept" in str(error).lower()
    return "two drops recovered on retry; a dead network parks after 3 tries"


def _hanging_ai(root):
    folder = _folder(root, "ai")
    sources = folder / "onboarding" / "sources"
    sources.mkdir(parents=True)
    (sources / "onboarding-answers.json").write_text(
        json.dumps({"email": "alex@example.com"}), "utf-8")
    facts = screening.Facts(folder, {"contact": ["alex@example.com"]}, {}, "")

    def invoker(host, tier, prompt, config):
        raise hosts.HostTimeout("writer timed out")

    fields = [{"label": "Email", "type": "email", "required": True, "options": []},
              {"label": "Do you have experience with SQL?", "type": "select",
               "required": True, "options": ["Yes", "No"]}]
    answers, report = screening.resolve(fields, facts, host="claude",
                                        invoker=invoker)
    assert answers.get("Email") == "alex@example.com"
    assert "Do you have experience with SQL?" not in answers
    assert report["parked"], report
    return "AI timeout parks only its questions; worker answers still fill"


def _db_locked(root):
    folder = _folder(root, "locked")
    fillsession.start(folder, "APP-1", URL, answers=ANSWERS)
    holder = sqlite3.connect(folder / "profile.db", timeout=5)
    try:
        holder.execute("BEGIN IMMEDIATE")
        holder.execute("UPDATE fill_sessions SET reason = 'held'")
        # readers see the last saved state and are not held up (WAL)
        started = time.monotonic()
        session = fillsession.get(folder, "APP-1")
        assert session and session["answers"] == ANSWERS
        assert time.monotonic() - started < 5
        with reading(folder) as read:
            assert read.execute("SELECT COUNT(*) FROM fill_sessions").fetchone()[0] == 1
    finally:
        holder.rollback()
        holder.close()
    return "a held write lock never blocks reading the session"


def _db_corrupt(root):
    folder = Path(root) / "corrupt"
    folder.mkdir(parents=True)
    blob = b"not a database at all" * 64
    (folder / "profile.db").write_bytes(blob)
    # every session surface degrades to no-session; the file is untouched
    assert fillsession.get(folder, "APP-1") is None
    assert fillsession.start(folder, "APP-1", URL, answers=ANSWERS) is None
    assert fillsession.waiting(folder) == []
    assert fillsession.reap(folder) == 0
    assert (folder / "profile.db").read_bytes() == blob
    return "corrupt database copy: no crash, no overwrite, plain absence"


def _disk_full(root):
    folder = _folder(root, "disk")
    real_write = Path.write_bytes

    def full(self, data):
        if self.suffix == ".part":
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_write(self, data)

    with mock.patch.object(Path, "write_bytes", full):
        try:
            downloads.save(folder, b"%PDF-1.4 fictional", "confirmation.pdf")
            raise AssertionError("disk-full save did not park")
        except ValueError as error:
            assert "space" in str(error).lower() or "disk" in str(error).lower(), error
    leftovers = list((folder / "documents").glob("*.part")) \
        if (folder / "documents").is_dir() else []
    assert not leftovers, leftovers
    return "disk full parks in plain words and leaves no partial file"


def _long_session_cleanup(root):
    folder = _folder(root, "cleanup")
    for n in range(30):
        app = f"APP-{n}"
        fillsession.start(folder, app, URL, answers=ANSWERS)
        fillsession.wait_for_candidate(folder, app, "signin", url=URL)
        _age(folder, app, expires_at=_past())
    changed = fillsession.reap(folder)
    assert changed == 30, changed
    assert fillsession.waiting(folder) == []
    assert fillsession.resumable(folder) == []
    return "30 expired waiting sessions reaped; nothing resurrects"


SCENARIOS = (
    ("browser killed mid-fill", _browser_killed),
    ("duplicate resume triggers", _duplicate_triggers),
    ("app restart mid-session", _app_restart),
    ("network drop mid-navigation", _network_drop),
    ("hanging AI writer", _hanging_ai),
    ("database locked", _db_locked),
    ("database corrupt copy", _db_corrupt),
    ("disk full on save", _disk_full),
    ("long-session cleanup", _long_session_cleanup),
)


def _rss_mb():
    try:
        import resource  # noqa: PLC0415 - Unix only; Windows reports 0
    except ImportError:
        return 0.0
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # Linux reports KiB, macOS bytes
    return peak / (1024 * 1024) if peak > 10_000_000 else peak / 1024


def soak(forms=50, root=None):
    """`forms` fill sessions back-to-back on fixtures: start, park,
    claim, record a filled result. Reports wall time and peak memory;
    asserts every session ends done and the store stays queryable."""
    own = root is None
    tmp = tempfile.TemporaryDirectory(prefix="visaly-soak-") if own else None
    try:
        folder = _folder(tmp.name if own else root, "soak")
        started = time.monotonic()
        for n in range(forms):
            app = f"APP-{n:04d}"
            fillsession.start(folder, app, URL, answers=ANSWERS)
            fillsession.wait_for_candidate(folder, app, "signin", url=URL)
            assert fillsession.claim(folder, app, owner="tab-1")
            session = fillsession.record_result(folder, app, {
                "ok": True, "filled_labels": list(ANSWERS), "left": []})
            assert session["state"] == "done", session["state"]
        seconds = time.monotonic() - started
        with reading(folder) as read:
            done = read.execute(
                "SELECT COUNT(*) FROM fill_sessions WHERE state = 'done'"
            ).fetchone()[0]
        assert done == forms, done
        return {"forms": forms, "seconds": round(seconds, 3),
                "per_form_ms": round(seconds * 1000 / max(forms, 1), 2),
                "peak_rss_mb": round(_rss_mb(), 1), "done": done}
    finally:
        if tmp:
            tmp.cleanup()


def run(forms=50):
    """The deterministic chaos subset plus a soak. Returns a report
    dict; a scenario failure is recorded, never raised, so one break
    does not hide the rest."""
    results = []
    with tempfile.TemporaryDirectory(prefix="visaly-chaos-") as root:
        for name, scenario in SCENARIOS:
            started = time.monotonic()
            try:
                detail = scenario(root)
                results.append({"name": name, "ok": True, "detail": detail,
                                "ms": round((time.monotonic() - started) * 1000, 1)})
            except Exception as error:  # noqa: BLE001 - report, don't hide
                results.append({"name": name, "ok": False,
                                "detail": f"{type(error).__name__}: {error}",
                                "ms": round((time.monotonic() - started) * 1000, 1)})
    report = {"scenarios": results, "soak": soak(forms),
              "ok": all(item["ok"] for item in results)}
    return report


def markdown(report):
    lines = ["# Visaly chaos/soak report", ""]
    for item in report["scenarios"]:
        mark = "PASS" if item["ok"] else "FAIL"
        lines.append(f"- {mark} {item['name']} ({item['ms']} ms): {item['detail']}")
    soak_line = report["soak"]
    lines += ["",
              f"Soak: {soak_line['forms']} forms in {soak_line['seconds']}s "
              f"({soak_line['per_form_ms']} ms/form), "
              f"peak memory {soak_line['peak_rss_mb']} MB, "
              f"{soak_line['done']} done.",
              "",
              "Fictional candidate, throwaway folders, nothing submitted."]
    return "\n".join(lines) + "\n"
