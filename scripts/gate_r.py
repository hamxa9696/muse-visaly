#!/usr/bin/env python3
"""Gate R harness (bit83): machine snapshots + upgrade/rollback.

Framework v5 Gate R asks what happens on machines that are not the
developer's clean checkout: a fresh install, a dirty/stale data
folder, a port already taken, a locked-down machine, an upgrade
(and rollback) over existing data, and a writer that is offline.
This harness rehearses every one of those that can be rehearsed
honestly on synthetic temp data, and names the rest UNPROVEN
(real user data N-1/N-2, the user's own Mac/Windows, a non-owner
human tester — see quality/GATE-R.md). Temp rehearsal is L3
integration evidence; it never upgrades itself to L5.

Scenarios (all state under a fresh temp directory, synthetic only):
  fresh             empty data home -> candidate + current schema
  dirty-stale       old schema + seeded rows + stale registry/partial
                    files -> migrates, data kept, verified backup made
  port-conflict     a foreign program holds the port -> plain refusal,
                    nothing started, foreign program untouched
  locked-down       symlinked data paths refused; read-only data
                    refused where permission bits are effective
                    (root/Windows: that sub-check is named UNPROVEN)
  upgrade-rollback  N-1 and N-2 schema -> upgrade with verified
                    backup -> rollback restores version + rows ->
                    re-upgrade; newer-than-code data refused plainly
  offline-writer    no writer installed/signed in (empty PATH/HOME,
                    broken fake binaries) -> plain next step, exit 3,
                    no traceback; skipped by name if a real writer
                    is found anyway and cannot be hidden

Usage: gate_r.py [--json] [--only NAME ...]
Exit 0 = no scenario failed (skips are named, not hidden); 1 = fail.
"""
import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from ja import db, desktop_launch, release  # noqa: E402

SCENARIOS = ("fresh", "dirty-stale", "port-conflict", "locked-down",
             "upgrade-rollback", "offline-writer")
UNPROVEN = ("real user data upgrade/rollback N-1/N-2 (L5)",
            "user's own Mac and Windows machines (L5)",
            "non-owner human tester pass (Gate R)",
            "installer signing/notarisation + dependency pinning")


class ScenarioFail(AssertionError):
    pass


def _check(condition, detail):
    if not condition:
        raise ScenarioFail(detail)


def _version(folder):
    connection = sqlite3.connect(
        f"file:{(Path(folder) / 'profile.db').as_posix()}?mode=ro",
        uri=True)
    try:
        return connection.execute("PRAGMA user_version").fetchone()[0]
    finally:
        connection.close()


def _seeded_folder(base, version, row="keep me"):
    """A real current database wound back to `version`, with data in
    a table migrations do not touch (same trick as test_release)."""
    folder = Path(base) / "candidate"
    folder.mkdir(parents=True, exist_ok=True)
    with db.transaction(folder, create=True):
        pass
    connection = sqlite3.connect(folder / "profile.db")
    connection.execute("CREATE TABLE gate_r_probe (x TEXT)")
    connection.execute("INSERT INTO gate_r_probe VALUES (?)", (row,))
    connection.execute(f"PRAGMA user_version = {version}")
    connection.commit()
    connection.close()
    return folder


def _probe_rows(folder):
    connection = sqlite3.connect(folder / "profile.db")
    try:
        return [r[0] for r in connection.execute(
            "SELECT x FROM gate_r_probe ORDER BY x")]
    finally:
        connection.close()


def scenario_fresh(base):
    home = Path(base) / "data"
    previous = os.environ.get("JA_DATA_HOME")
    os.environ["JA_DATA_HOME"] = str(home)
    try:
        folder = db.candidate_root("gate-r", create=True)
        with db.transaction(folder, create=True) as connection:
            tables = {r[0] for r in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        _check(_version(folder) == db.SCHEMA_VERSION,
               "fresh database not at current schema")
        _check(db.expected_tables(db.SCHEMA_VERSION) <= tables,
               "fresh database missing expected tables")
        _check(release.healthy(folder), "fresh folder not healthy")
        return f"schema v{db.SCHEMA_VERSION}, {len(tables)} tables, healthy"
    finally:
        if previous is None:
            os.environ.pop("JA_DATA_HOME", None)
        else:
            os.environ["JA_DATA_HOME"] = previous


def scenario_dirty_stale(base):
    version = db.SCHEMA_VERSION - 2
    folder = _seeded_folder(base, version)
    # Stale leftovers a dirty machine carries: an old server registry,
    # a half-written state file, an old pairing record.
    (folder / "server-registry.json").write_text(json.dumps(
        {"url": "http://127.0.0.1:8765", "build": "bit51-1",
         "pid": 999999}), "utf-8")
    (folder / "state.json.tmp").write_text('{"step": "prof', "utf-8")
    (folder / "pairing.json").write_text(json.dumps(
        {"code": "stale-code", "build": "bit51-1"}), "utf-8")
    _check(release.healthy(folder),
           "dirty/stale folder should be upgradeable, not refused")
    with db.transaction(folder):
        pass
    _check(_version(folder) == db.SCHEMA_VERSION,
           "stale schema did not migrate to current")
    _check(_probe_rows(folder) == ["keep me"],
           "seeded data lost in migration")
    backups = release.list_backups(folder)
    _check(any(b.get("schema_version") == version for b in backups),
           "no verified pre-migration backup at the old version")
    return (f"v{version} -> v{db.SCHEMA_VERSION}, rows kept, "
            f"{len(backups)} verified backup(s), stale files left alone")


def scenario_port_conflict(base):
    class Foreign(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"<html><title>Some Other App</title></html>"
            self.send_response(200)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Foreign)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{port}"
        seen = desktop_launch.probe_server(url)
        _check(seen["state"] == "other",
               f"foreign server probed as {seen['state']!r}, not 'other'")

        def forbidden_starter():
            raise ScenarioFail("starter called despite port conflict")

        result = desktop_launch._ensure_current_server_one(
            url=url, starter=forbidden_starter)
        _check(not result["server_ready"], "claimed ready on foreign port")
        _check("Something else" in (result.get("error") or ""),
               f"refusal not plain words: {result.get('error')!r}")
        _check(desktop_launch.probe_server(url)["state"] == "other",
               "foreign program was disturbed")
        return (f"foreign holder of port {port} refused in plain words, "
                "nothing started, foreign program untouched")
    finally:
        server.shutdown()
        server.server_close()


def scenario_locked_down(base):
    notes = []
    # Symlinked data paths: a locked-down/managed machine (or a sync
    # folder) must not silently redirect candidate data.
    home = Path(base) / "data"
    (home / "candidates").mkdir(parents=True)
    real = Path(base) / "elsewhere"
    real.mkdir()
    link = home / "candidates" / "gate-r"
    try:
        link.symlink_to(real, target_is_directory=True)
    except OSError:
        notes.append("symlink sub-check unavailable on this platform")
    else:
        previous = os.environ.get("JA_DATA_HOME")
        os.environ["JA_DATA_HOME"] = str(home)
        try:
            try:
                db.candidate_root("gate-r", create=True)
            except ValueError:
                notes.append("symlinked candidate folder refused")
            else:
                raise ScenarioFail("symlinked candidate folder accepted")
        finally:
            if previous is None:
                os.environ.pop("JA_DATA_HOME", None)
            else:
                os.environ["JA_DATA_HOME"] = previous
    folder = _seeded_folder(Path(base) / "dbcase", db.SCHEMA_VERSION)
    # Read-only data: only meaningful where permission bits bind.
    # As root (this VM) or on Windows they may not; name it, never fake.
    db_file = folder / "profile.db"
    before = hashlib.sha256(db_file.read_bytes()).hexdigest()
    os.chmod(db_file, 0o444)
    os.chmod(folder, 0o555)
    try:
        if os.access(db_file, os.W_OK):
            notes.append("read-only sub-check UNPROVEN here "
                         "(permission bits not effective for this user)")
        else:
            try:
                with db.transaction(folder) as connection:
                    connection.execute(
                        "INSERT INTO gate_r_probe VALUES ('nope')")
            except Exception:
                notes.append("read-only data refused, nothing written")
            else:
                raise ScenarioFail("write succeeded on read-only data")
            _check(hashlib.sha256(db_file.read_bytes()).hexdigest()
                   == before, "read-only database bytes changed")
    finally:
        os.chmod(folder, 0o755)
        os.chmod(db_file, 0o600)
    return "; ".join(notes)


def scenario_upgrade_rollback(base):
    details = []
    for back in (1, 2):
        version = db.SCHEMA_VERSION - back
        folder = _seeded_folder(Path(base) / f"n{back}", version,
                                row=f"n-{back} row")
        with db.transaction(folder):  # upgrade
            pass
        _check(_version(folder) == db.SCHEMA_VERSION,
               f"N-{back} upgrade did not reach current schema")
        _check(_probe_rows(folder) == [f"n-{back} row"],
               f"N-{back} upgrade lost rows")
        backups = [b for b in release.list_backups(folder)
                   if b.get("schema_version") == version]
        _check(backups, f"N-{back} upgrade made no verified backup")
        backup = Path(backups[0]["file"])
        manifest = json.loads(
            backup.with_suffix(".json").read_text("utf-8"))
        _check(manifest["sha256"] == hashlib.sha256(
            backup.read_bytes()).hexdigest(),
            f"N-{back} backup manifest hash does not verify")
        result = release.restore(folder, backup)  # rollback
        _check(result["schema_version"] == version,
               f"N-{back} rollback restored wrong version")
        _check(result.get("previous_kept_as"),
               f"N-{back} rollback kept no pre-restore copy")
        _check(_probe_rows(folder) == [f"n-{back} row"],
               f"N-{back} rollback lost rows")
        with db.transaction(folder):  # re-upgrade after rollback
            pass
        _check(_version(folder) == db.SCHEMA_VERSION,
               f"N-{back} re-upgrade after rollback failed")
        details.append(f"N-{back} v{version}->v{db.SCHEMA_VERSION}"
                       "->rollback->re-upgrade, rows kept")
    # Newer-than-code data: plain refusal, bytes unchanged.
    folder = _seeded_folder(Path(base) / "newer", db.SCHEMA_VERSION + 1)
    before = hashlib.sha256(
        (folder / "profile.db").read_bytes()).hexdigest()
    try:
        with db.transaction(folder):
            pass
    except ValueError as error:
        _check("newer version" in str(error),
               f"newer-data refusal not plain: {error}")
    else:
        raise ScenarioFail("newer-than-code data was opened")
    _check(hashlib.sha256((folder / "profile.db").read_bytes())
           .hexdigest() == before, "newer-data refusal changed bytes")
    details.append("newer-than-code refused plainly, unchanged")
    return "; ".join(details)


def scenario_offline_writer(base):
    home = Path(base) / "home"
    home.mkdir(parents=True)
    bindir = Path(base) / "bin"
    bindir.mkdir()
    # Broken fake writers on PATH: present, but they fail at once.
    for name in ("claude", "codex"):
        fake = bindir / (name + (".cmd" if sys.platform == "win32"
                                 else ""))
        fake.write_text("@echo off\r\nexit /b 1\r\n"
                        if sys.platform == "win32"
                        else "#!/bin/sh\nexit 1\n", "utf-8")
        if sys.platform != "win32":
            fake.chmod(0o755)
    env = {"HOME": str(home), "USERPROFILE": str(home),
           "APPDATA": str(home), "LOCALAPPDATA": str(home),
           "PATH": str(bindir), "PYTHONPATH": str(ROOT / "src"),
           "JA_DATA_HOME": str(Path(base) / "data"),
           "NO_PROXY": "127.0.0.1,localhost"}
    if sys.platform == "win32":
        env["SystemRoot"] = os.environ.get("SystemRoot", r"C:\Windows")
    done = subprocess.run(
        [sys.executable, "-m", "ja.writer_check"],
        capture_output=True, text=True, timeout=120, env=env,
        cwd=str(ROOT))
    output = done.stdout + done.stderr
    _check("Traceback" not in output,
           f"offline writer produced a traceback:\n{output[-500:]}")
    if done.returncode == 0:
        return ("SKIP: a real writer was found despite empty "
                "PATH/HOME; offline state cannot be simulated here")
    _check(done.returncode == 3,
           f"writer_check exit {done.returncode}, expected 3 (none ready)")
    _check("None is ready yet" in output,
           f"no plain next step for offline writer:\n{output[-500:]}")
    return "no writer ready -> plain next step, exit 3, no traceback"


RUNNERS = {
    "fresh": scenario_fresh,
    "dirty-stale": scenario_dirty_stale,
    "port-conflict": scenario_port_conflict,
    "locked-down": scenario_locked_down,
    "upgrade-rollback": scenario_upgrade_rollback,
    "offline-writer": scenario_offline_writer,
}


def run(only=None):
    results = []
    for name in SCENARIOS:
        if only and name not in only:
            continue
        with tempfile.TemporaryDirectory(
                prefix=f"visaly-gate-r-{name}-") as base:
            try:
                detail = RUNNERS[name](Path(base))
                status = "skip" if detail.startswith("SKIP:") else "pass"
            except Exception as error:  # named failure, never hidden
                status, detail = "fail", f"{type(error).__name__}: {error}"
        results.append({"scenario": name, "status": status,
                        "detail": detail})
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--only", nargs="*", choices=SCENARIOS)
    args = parser.parse_args(argv)
    results = run(only=set(args.only) if args.only else None)
    failed = [r for r in results if r["status"] == "fail"]
    if args.json:
        print(json.dumps({"results": results,
                          "unproven": list(UNPROVEN)}, indent=2))
    else:
        for result in results:
            print(f"{result['status'].upper()} gate-r "
                  f"{result['scenario']} - {result['detail']}")
        for item in UNPROVEN:
            print(f"[gate-r] UNPROVEN: {item}")
        print("GATE R " + ("FAIL" if failed else
                           "PASS (temp-data rehearsal, L3; "
                           "UNPROVEN items named above)"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
