"""Round-2 slice B: race / state / error-injection regressions.

Items 24 (extension/agent.js typed loss) and 25 (web API timeout body)
are owned by other agents and intentionally not covered here.
Extension items 7/15/16/17 live in tests/extension_harness.js.
"""

import contextlib
import http.client
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from ja import (desktop_launch, downloads, extension_place, fillsession,
                formdb, hosts, setupchecks, workerroute, workflow)
from ja.db import transaction
from ja.web import campaign, firstrun, handoff, sources, tasks
from ja.writer import llm

ROOT = Path(__file__).resolve().parent.parent
URL = "https://acme.example/apply"


class FolderCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name) / "candidate"
        self.folder.mkdir()
        with transaction(self.folder, create=True):
            pass
        patch = mock.patch.object(handoff.state, "folder",
                                  return_value=self.folder)
        patch.start()
        self.addCleanup(patch.stop)
        for held in (handoff._slots, handoff._signin, handoff._followed,
                     handoff._stale, handoff._opening, handoff._done_seen,
                     handoff._jobs):
            held.clear()
            self.addCleanup(held.clear)

    def age(self, app, **fields):
        with transaction(self.folder) as connection:
            for name, value in fields.items():
                connection.execute(
                    f"UPDATE fill_sessions SET {name} = ? WHERE app_id = ?",
                    (value, app))

    def stamp(self, **delta):
        return (datetime.now(UTC) + timedelta(**delta)).isoformat(
            timespec="seconds")


class Queue:
    def __init__(self):
        schema = (ROOT / "src/ja/migrations/0007_web.sql").read_text()
        self.connection = sqlite3.connect(":memory:",
                                          check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(
            schema.split("CREATE TABLE sentence_feedback")[0])
        self.lock = threading.Lock()

    @contextlib.contextmanager
    def db(self):
        with self.lock:
            yield self.connection
            self.connection.commit()

    def add(self, task_id, ref="J-1", payload=None, kind="write",
            status="running"):
        with self.lock:
            self.connection.execute(
                "INSERT INTO web_tasks(id, kind, ref, payload_json, status,"
                " created_at) VALUES (?, ?, ?, ?, ?, '2026-12-18T10:00:00')",
                (task_id, kind, ref, json.dumps(payload or {}), status))
            self.connection.commit()

    def row(self, task_id):
        with self.lock:
            return dict(self.connection.execute(
                "SELECT * FROM web_tasks WHERE id=?", (task_id,)).fetchone())


class TasksRace(FolderCase):
    def setUp(self):
        super().setUp()
        self.queue = Queue()
        for patch in (mock.patch.object(tasks.state, "db", self.queue.db),
                      mock.patch.object(tasks.state, "folder",
                                        return_value=self.folder)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_1_cancelled_task_child_never_spawns(self):
        self.queue.add("W-1")
        self.assertTrue(tasks.cancel("W-1")["cancelled"])
        with mock.patch.object(tasks.subprocess, "Popen") as popen:
            with self.assertRaises(tasks.TaskCancelled):
                tasks._child("W-1", ["ja.writer.cli"], lambda m: None,
                             model=False)
        popen.assert_not_called()

    def test_1_batch_cancel_requeues_the_rest(self):
        self.queue.add("W-1", payload={"app_id": "APP-1"})
        self.queue.add("W-2", ref="J-2", payload={"app_id": "APP-2"})
        tasks.cancel("W-1")
        with mock.patch.object(tasks, "_child",
                               side_effect=tasks.TaskCancelled):
            tasks.run_writes([self.queue.row("W-1"),
                              self.queue.row("W-2")], "codex")
        self.assertEqual("cancelled", self.queue.row("W-1")["status"])
        self.assertEqual("queued", self.queue.row("W-2")["status"])

    def test_2_cloud_writer_oserror_does_not_kill_lane(self):
        task = {"kind": "write",
                "payload_json": json.dumps({"app_id": "APP-1"})}
        with mock.patch.object(tasks.policy, "load",
                               side_effect=OSError("policy unreadable")):
            self.assertIsNone(tasks.cloud_writer(task))
        # The lane itself: routing blows up, the task still runs and
        # the worker survives to take the next one.
        self.queue.add("W-9", kind="search", status="queued")
        stop = threading.Event()
        with mock.patch.object(tasks, "cloud_writer",
                               side_effect=OSError("boom")), \
                mock.patch.object(tasks, "_run", return_value={"ok": True}):
            worker = threading.Thread(target=tasks.worker, args=(stop,),
                                      daemon=True)
            worker.start()
            deadline = time.time() + 5
            while self.queue.row("W-9")["status"] != "done" \
                    and time.time() < deadline:
                time.sleep(0.02)
            stop.set()
            tasks._wake.set()
            worker.join(10)
        self.assertEqual("done", self.queue.row("W-9")["status"])
        self.assertFalse(worker.is_alive())


class HandoffRace(FolderCase):
    def mock_open(self, launch):
        data = {"app": "APP-aaaaaa", "url": URL, "answers": {}}
        return [mock.patch.object(handoff, "payload", return_value=data),
                mock.patch.object(handoff, "helper",
                                  return_value=(self.folder, "build1")),
                mock.patch.object(handoff, "tidy"),
                mock.patch.object(handoff, "browser_binary",
                                  return_value=Path("/bin/true")),
                mock.patch.object(handoff, "_main_pid", return_value=None),
                # Success spawns _resume_others in a background thread
                # and brings the browser to front: both would touch
                # the candidate folder after the test ends (the
                # resume thread recreating profile.db-wal during
                # TemporaryDirectory cleanup was the Directory-not-
                # empty flake), and neither is under test here.
                mock.patch.object(handoff, "_resume_others"),
                mock.patch.object(handoff, "_front"),
                mock.patch.object(handoff, "launch", launch)]

    def test_3_concurrent_open_filled_one_owner_no_keyerror(self):
        entered, release = threading.Event(), threading.Event()

        def launch(*_a, **_k):
            entered.set()
            release.wait(5)
            slot = handoff._slots["APP-aaaaaa"]
            slot["asked"] = True
            handoff.done("APP-aaaaaa", {"ok": True, "filled": 1},
                         handoff.token())
            return True

        patches = self.mock_open(launch)
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        out = {}
        first = threading.Thread(
            target=lambda: out.setdefault(
                "r", handoff.open_filled("APP-aaaaaa")), daemon=True)
        first.start()
        self.assertTrue(entered.wait(5))
        with self.assertRaisesRegex(ValueError, "already opening"):
            handoff.open_filled("APP-aaaaaa")
        release.set()
        first.join(5)
        self.assertFalse(first.is_alive())
        self.assertTrue(out["r"]["ok"])
        self.assertNotIn("APP-aaaaaa", handoff._slots)

    def test_6_launch_refusal_parks_not_stuck_filling(self):
        patches = self.mock_open(lambda *_a, **_k: False)
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        with self.assertRaisesRegex(ValueError, "already opening"):
            handoff.open_filled("APP-aaaaaa")
        self.assertEqual("parked",
                         fillsession.get(self.folder, "APP-aaaaaa")["state"])

    def test_5_duplicate_and_stale_done_never_overwrite(self):
        fillsession.start(self.folder, "APP-aaaaaa", URL, answers={})
        fillsession.wait_for_candidate(self.folder, "APP-aaaaaa", "signin")
        good = handoff.token()
        # Stale: nobody claimed this waiting session for filling.
        self.assertFalse(handoff.done(
            "APP-aaaaaa", {"ok": True, "filled": 9}, good))
        self.assertEqual("waiting-login",
                         fillsession.get(self.folder, "APP-aaaaaa")["state"])
        self.assertIsNotNone(fillsession.claim(
            self.folder, "APP-aaaaaa", owner=7))
        result = {"ok": True, "filled": 2, "filled_labels": ["Email"],
                  "left": [], "host": "acme.example"}
        with mock.patch.object(handoff, "_resume_others"):
            self.assertTrue(handoff.done("APP-aaaaaa", result, good))
            # Identical retry: harmless no-op. Different: refused.
            self.assertTrue(handoff.done("APP-aaaaaa", dict(result), good))
            self.assertFalse(handoff.done(
                "APP-aaaaaa", {"ok": False, "why": "stale tab"}, good))
        session = fillsession.get(self.folder, "APP-aaaaaa")
        self.assertEqual("done", session["state"])
        self.assertEqual(["Email"], session["filled"])

    def test_13_running_ai_job_not_evicted_at_900s(self):
        job = {"done": threading.Event(), "result": None,
               "at": time.time() - 2000, "seconds": 60,
               "collected": None, "grace": 30}
        handoff._jobs["k"] = job
        called = []
        with mock.patch.object(handoff, "JOB_INLINE", 0.01):
            out = handoff._job("k", lambda: called.append(1))
        self.assertTrue(out["pending"])
        self.assertEqual([], called)
        self.assertIs(handoff._jobs["k"], job)

    def test_14_empty_token_regenerated_and_never_matches(self):
        path = self.folder / "browser" / "filler.token"
        path.parent.mkdir(parents=True)
        path.write_text("  \n", "utf-8")
        self.assertTrue(handoff.token(self.folder))
        self.assertTrue(handoff.identity()["pairing_ready"])
        self.assertFalse(handoff.known(""))
        self.assertFalse(handoff.known(None))

    def test_15_seen_newest_wins_and_empty_hello_keeps_proof(self):
        data_root = Path(self.tmp.name) / "data"
        for base, at, build in ((self.folder, "2026-12-01T00:00:00Z", "old"),
                                (data_root, "2026-12-18T00:00:00Z", "bit53-1")):
            seen = base / "browser" / "extension-seen.json"
            seen.parent.mkdir(parents=True, exist_ok=True)
            seen.write_text(json.dumps(
                {"at": at, "build": build,
                 "permission": {"state": "granted", "https": True}}), "utf-8")
        with mock.patch.dict(os.environ, {"JA_DATA_HOME": str(data_root)}):
            seen = handoff.extension_seen(self.folder)
        self.assertEqual("bit53-1", seen["build"])
        good = handoff.token()
        self.assertTrue(handoff.hello(
            "extension", good, build="bit53-1",
            permission={"state": "granted", "https": True, "tabs": True,
                        "canAutoFill": True}))
        self.assertTrue(handoff.hello("extension", good, build="",
                                      permission=None))
        kept = json.loads((self.folder / "browser"
                           / "extension-seen.json").read_text("utf-8"))
        self.assertEqual("bit53-1", kept["build"])
        self.assertEqual("granted", kept["permission"]["state"])


class FillSessionState(FolderCase):
    def test_4_start_preserves_live_claim(self):
        fillsession.start(self.folder, "APP-aaaaaa", URL,
                          answers={"Email": "a@example.com"})
        fillsession.wait_for_candidate(self.folder, "APP-aaaaaa", "signin")
        token = fillsession.claim(self.folder, "APP-aaaaaa", owner=7)
        self.assertIsNotNone(token)
        again = fillsession.start(self.folder, "APP-aaaaaa", URL,
                                  answers={"Name": "Alex"})
        self.assertEqual("filling", again["state"])
        self.assertEqual(token, again["claim_token"])
        self.assertEqual("Alex", again["answers"]["Name"])

    def test_6_reap_stranded_filling_and_verifying(self):
        for app, state in (("APP-aaaaaa", "filling"),
                           ("APP-bbbbbb", "verifying")):
            fillsession.start(self.folder, app, URL)
            self.age(app, state=state, claim_token=None, claim_until=None,
                     updated_at=self.stamp(minutes=-30))
        self.assertEqual(2, fillsession.reap(self.folder))
        for app in ("APP-aaaaaa", "APP-bbbbbb"):
            self.assertEqual("parked",
                             fillsession.get(self.folder, app)["state"])

    def test_10_ownerless_heartbeat_never_extends(self):
        fillsession.start(self.folder, "APP-aaaaaa", URL)
        fillsession.wait_for_candidate(self.folder, "APP-aaaaaa", "signin")
        fillsession.claim(self.folder, "APP-aaaaaa", owner=7)
        soon = self.stamp(seconds=30)
        self.age("APP-aaaaaa", claim_until=soon)
        beat = fillsession.heartbeat(self.folder, "APP-aaaaaa")
        self.assertTrue(beat["claimed_by_other"])
        self.assertEqual(soon, fillsession.get(
            self.folder, "APP-aaaaaa")["claim_until"])

    def test_11_robot_gate_reaps_to_waiting_user(self):
        fillsession.start(self.folder, "APP-aaaaaa", URL)
        fillsession.wait_for_candidate(self.folder, "APP-aaaaaa", "robot")
        fillsession.claim(self.folder, "APP-aaaaaa", owner=7)
        self.age("APP-aaaaaa", claim_until=self.stamp(minutes=-1))
        fillsession.reap(self.folder)
        self.assertEqual("waiting-user",
                         fillsession.get(self.folder, "APP-aaaaaa")["state"])

    def test_12_illegal_transitions_refused(self):
        fillsession.start(self.folder, "APP-aaaaaa", URL)
        fillsession.wait_for_candidate(self.folder, "APP-aaaaaa", "signin")
        self.assertEqual("waiting-login", fillsession.transition(
            self.folder, "APP-aaaaaa", "done")["state"])
        self.age("APP-aaaaaa", state="expired")
        self.assertEqual("expired", fillsession.transition(
            self.folder, "APP-aaaaaa", "filling")["state"])
        self.age("APP-aaaaaa", state="parked")
        self.assertEqual("parked", fillsession.transition(
            self.folder, "APP-aaaaaa", "done")["state"])


class DesktopLaunch(FolderCase):
    def test_8_newer_server_is_current_not_stale(self):
        def fetch(url, timeout=1.5):
            return 200, json.dumps({"app": "Visaly", "pairing_protocol": 2,
                                    "extension_build": "bit58-1"})
        seen = desktop_launch.probe_server(
            "http://127.0.0.1:8765", fetch=fetch, expected="bit53-1")
        self.assertEqual("current", seen["state"])

    def test_8_is_own_server_not_broad(self):
        root = "/Users/x/Visaly"
        own = desktop_launch.is_own_server
        self.assertTrue(own(f"{root}/.venv/bin/python -m ja.web.app", root))
        self.assertTrue(own(f"{root}/.venv/bin/visaly", root))
        self.assertFalse(own(f"{root}/.venv/bin/python -m ja.desktop_launch",
                             root))
        self.assertFalse(own(f"{root}/.venv/bin/python other.py", root))
        self.assertFalse(own(f"{root}-evil/.venv/bin/python -m ja.web.app",
                             root))
        self.assertFalse(own(f"/usr/bin/python {root}/notes -m ja.web.app",
                             root))
        self.assertFalse(own(f"{root}/visaly-backup/run", root))

    def test_9_concurrent_launchers_start_one_server(self):
        data = Path(self.tmp.name) / "data"
        started, lock = [], threading.Lock()
        state = {"current": False}

        def probe_url(url):
            return {"state": "current" if state["current"] else "down",
                    "build": "bit53-1" if state["current"] else "",
                    "status": 200 if state["current"] else None,
                    "expected": "bit53-1"}

        def starter():
            with lock:
                started.append(1)
            time.sleep(0.3)
            state["current"] = True
            return mock.Mock(poll=lambda: None)

        results = []
        with mock.patch.dict(os.environ, {"JA_DATA_HOME": str(data)}):
            threads = [threading.Thread(
                target=lambda: results.append(
                    desktop_launch.ensure_current_server(
                        url="http://127.0.0.1:8765", probe_url=probe_url,
                        starter=starter,
                        starter_port=lambda p: starter(),
                        sleeper=lambda _s: None)), daemon=True)
                for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(10)
        self.assertEqual(1, len(started))
        self.assertTrue(all(r["server_ready"] for r in results))


class LocksAndClaims(FolderCase):
    def test_18_file_lock_not_stolen_or_deleted(self):
        folder = Path(self.tmp.name) / "record"
        with extension_place._FileLock(folder) as held:
            self.assertTrue(held.acquired)
            second = extension_place._FileLock(folder, timeout=0.1)
            with second:
                self.assertFalse(second.acquired)
            self.assertTrue(held.path.is_file())
        self.assertTrue(held.path.is_file())  # exit deletes nothing

    def test_18_future_last_open_is_not_a_cooldown(self):
        folder = Path(self.tmp.name) / "record"
        session, _ = extension_place.ensure_session(folder)
        session["last_open"] = {"k": time.time() + 86400}
        extension_place._save_session(folder, session)
        allowed, _why = extension_place.claim_browser_open(
            folder, "test", "k", now=time.time())
        self.assertTrue(allowed)

    def test_19_workerroute_concurrent_claims_one_winner(self):
        results = []
        threads = [threading.Thread(
            target=lambda: results.append(
                workerroute.claim(self.folder, URL, now=1000.0)),
            daemon=True) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual(1, results.count(0))
        self.assertEqual(7, sum(1 for r in results if r > 0))


class Misc(FolderCase):
    def test_20_downloads_digest_name_never_overwritten(self):
        data = b"%PDF-1.4 new copy"
        import hashlib
        digest = hashlib.sha256(data).hexdigest()
        documents = self.folder / "documents"
        documents.mkdir()
        (documents / "offer.pdf").write_bytes(b"%PDF-1.4 first")
        planted = documents / f"offer ({digest[:8]}).pdf"
        planted.write_bytes(b"%PDF-1.4 planted, different")
        out = downloads.save(self.folder, data, "offer.pdf")
        self.assertEqual(b"%PDF-1.4 planted, different",
                         planted.read_bytes())
        self.assertEqual(data, Path(out["file"]).read_bytes())
        self.assertIn("-2", out["name"])

    def test_21_ai_log_failure_keeps_answer(self):
        def bad_log(*_a):
            raise OSError("database locked")
        with mock.patch.object(hosts, "_what",
                               return_value=(None, hosts.FORM)):
            value, _tier = hosts.ask(
                "answer_question", {}, lambda result: result, host="codex",
                log=bad_log, invoker=lambda *_a: '{"ok": true}',
                config={"tiers": ["standard"],
                        "tasks": {"answer_question": "standard"}})
        self.assertEqual({"ok": True}, value)

    def test_22_llm_retries_504_and_incomplete_read(self):
        ok = mock.MagicMock()
        ok.__enter__.return_value.read.return_value = b'{"ok": true}'
        ok.__exit__.return_value = False
        for failure in (urllib.error.HTTPError(
                            "https://x", 504, "gateway", {}, None),
                        http.client.IncompleteRead(b"partial")):
            with mock.patch.object(llm.urllib.request, "urlopen",
                                   side_effect=[failure, ok]), \
                    mock.patch.object(llm.time, "sleep"):
                self.assertEqual({"ok": True},
                                 llm.post("https://x", {}, {}))

    def test_23_pairing_proof_missing_build_fails(self):
        seen = {"at": datetime.now(UTC).isoformat(), "build": ""}
        self.assertFalse(setupchecks.pairing_proof(
            {"expected_build": "bit53-1"}, seen))

    def test_23_setupchecks_older_collect_never_overwrites(self):
        setupchecks._CACHE.update(at=0.0, value=None, key=None, started=0.0)
        self.addCleanup(lambda: setupchecks._CACHE.update(
            at=0.0, value=None, key=None, started=0.0))
        entered, release = threading.Event(), threading.Event()
        calls = []

        def writers(runner=None):
            calls.append(1)
            if len(calls) == 1:
                entered.set()
                release.wait(5)
                marker = "older"
            else:
                marker = "newer"
            return {"codex": {"label": marker, "found": True,
                              "answered": True, "version": marker,
                              "signed_in": True, "linked": True}}

        with mock.patch.object(setupchecks, "_writer_probes", writers), \
                mock.patch.object(setupchecks, "_local_writer",
                                  return_value={"state": "ready"}), \
                mock.patch.object(setupchecks, "_extension",
                                  return_value={}), \
                mock.patch.object(setupchecks, "_form_database",
                                  return_value={}), \
                mock.patch.object(setupchecks, "chrome_path",
                                  return_value="/chrome"):
            older = threading.Thread(
                target=lambda: setupchecks.collect(self.folder, force=True),
                daemon=True)
            older.start()
            self.assertTrue(entered.wait(5))
            newer = setupchecks.collect(self.folder, force=True)
            release.set()
            older.join(5)
        self.assertEqual("newer", newer["writers"]["codex"]["version"])
        self.assertEqual("newer", setupchecks._CACHE["value"]
                         ["writers"]["codex"]["version"])

    def test_26_db_transaction_does_not_borrow_umask(self):
        before = os.umask(0o022)
        try:
            with transaction(self.folder):
                borrowed = os.umask(0o022)
                if sys.platform != "win32":
                    # Windows umask knows only read/write bits; 0o022
                    # has no meaning there. POSIX must be untouched.
                    self.assertEqual(0o022, borrowed)
            results = []

            def work(n):
                with transaction(self.folder) as connection:
                    connection.execute("SELECT 1")
                results.append(n)
            threads = [threading.Thread(target=work, args=(n,), daemon=True)
                       for n in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(10)
            self.assertEqual(4, len(results))
        finally:
            os.umask(before)

    def test_27_workflow_rejected_result_not_charged_repeatedly(self):
        with transaction(self.folder) as connection:
            connection.execute(
                "INSERT INTO profile_revisions(digest, profile_json,"
                " confirmed_at) VALUES ('d', '{}', '1')")
            connection.execute(
                "INSERT INTO jobs(id, source, external_id, content_hash,"
                " job_json) VALUES ('J-1', 'x', '1', 'h', '{}')")
            connection.execute(
                "INSERT INTO applications(id, job_id, profile_digest, state,"
                " model_json) VALUES ('APP-1', 'J-1', 'd', 'qualified', '{}')")
            connection.execute(
                "INSERT INTO tasks(id, type, application_id, payload_json,"
                " status, lease_id, leased_until) VALUES ('T-1',"
                " 'write_letter', 'APP-1', '{}', 'leased', 'lease', ?)",
                (int(time.time()) + 600,))
            for _ in range(3):
                code, _out = workflow.complete(
                    connection, self.folder, "T-1", "lease",
                    {"letter": "x" * 20000})
                self.assertEqual(2, code)
            self.assertEqual(0, sum(workflow.ledger(connection).values()))

    def test_28_robots_429_denies_and_transient_expires(self):
        sources._robots.clear()
        self.addCleanup(sources._robots.clear)

        def limited(url, accept):
            raise urllib.error.HTTPError(url, 429, "slow down", {}, None)
        self.assertFalse(sources.allowed("https://a.example/jobs", limited))
        # Age the transient entry past its short TTL: re-read, allowed.
        rules, at, ttl = sources._robots["a.example"]
        sources._robots["a.example"] = (rules, at - ttl - 1, ttl)
        self.assertTrue(sources.allowed(
            "https://a.example/jobs", lambda url, accept: "User-agent: *\n"))

    def test_29_installer_marker_before_venv(self):
        sh = (ROOT / "install.sh").read_text("utf-8")
        self.assertLess(sh.index('touch "$venv/.rolecraft-managed"'),
                        sh.index('"$python_bin" -m venv "$venv"'))
        ps1 = (ROOT / "install.ps1").read_text("utf-8")
        self.assertLess(ps1.index("'.rolecraft-managed'"),
                        ps1.index('& $python -m venv "$venv"'))

    def test_30_campaign_batch_count_after_consent(self):
        with mock.patch.object(campaign.state, "folder",
                               return_value=self.folder), \
                mock.patch.object(campaign.policy, "auto_submit_enabled",
                                  return_value=False), \
                mock.patch.object(campaign, "batches") as batches, \
                mock.patch.object(campaign.fresh, "save") as save:
            with self.assertRaises(PermissionError):
                campaign.start_batch(["J-1"])
        batches.assert_not_called()
        save.assert_not_called()

    def test_31_firstrun_thread_start_failure_not_stuck(self):
        firstrun._build.update(state="idle", error=None)
        self.addCleanup(lambda: firstrun._build.update(
            state="idle", error=None))

        class BadRunner:
            def __init__(self, **_kwargs):
                pass

            def start(self):
                raise RuntimeError("can't start new thread")
        with mock.patch.object(firstrun, "current",
                               return_value=("x", self.folder)), \
                mock.patch.object(firstrun, "chosen_writer",
                                  return_value="codex"), \
                mock.patch.object(firstrun, "status",
                                  return_value={"ok": True}):
            firstrun.build_profile(runner=BadRunner)
        self.assertEqual("error", firstrun._build["state"])

    def test_32_formdb_opt_out_during_import_wins(self):
        def import_and_opt_out(folder, pack):
            formdb._save_state(folder, opted_out=True)  # another process
            return {"imported": 1}
        with mock.patch.object(formdb.structure, "import_bundled",
                               side_effect=import_and_opt_out), \
                mock.patch.object(formdb.structure, "forget_bundled",
                                  return_value={"forgotten": 1}) as forget:
            out = formdb.ensure_current(self.folder)
        self.assertEqual("opted out", out["skipped"])
        forget.assert_called_once()
        self.assertTrue(formdb.status(self.folder)["opted_out"])


if __name__ == "__main__":
    unittest.main()
