"""python -m ja.web.reset [--yes]

Start the job search over: every found job, application and task is deleted, and the
candidate's set-up is kept. Run it with Visaly stopped. A copy of everything it deletes goes to
writer/backups/reset-<time> first, so it can be put back by hand.

Deleted: found jobs (vacancies, jobs, saved jobs), applications with their folders (CVs,
letters, answers), their outcomes and send attempts, the task list and run history, the last
batch run, Job Bank's "already seen" list, AI-call notes and board-fetch records, and the
dashboard's fresh-start markers.
Kept: the profile and its revisions, documents, goals and answers, the answer bank, what
Visaly learned about forms, the browser's sign-ins, settings, the official sponsor lists and
the employer job boards found so far.
"""

import json
import logging
import shutil
import socket
import sqlite3
import sys
import time
from contextlib import closing

from .. import policy
from ..db import data_root

log = logging.getLogger(__name__)
from . import state

TABLES = ("fill_sessions", "field_events", "form_runs", "sentence_feedback",
          "application_outcomes", "submission_attempts", "token_ledger", "tasks",
          "applications", "saved_jobs", "jobs", "vacancies", "web_tasks",
          "run_events", "board_fetches", "board_limits", "agent_calls")
FILES = ("dashboard-run.json", "jobbank-seen.json")
FOLDERS = ("applications",)


def running(port=None):
    """True when a Visaly answers on this computer (its tasks would write as this deletes)."""
    import os  # noqa: PLC0415

    try:
        port = int(port or os.environ.get("VISALY_PORT") or 8765)
    except (TypeError, ValueError):
        port = 8765
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def reset(folder=None):
    """Back up, then delete the job search. Returns what was removed and where the copy is.

    Atomic-ish: everything is backed up and validated before anything is
    deleted; the folders/files move to a staging name first and only go
    for good after the database transaction commits, so a failure midway
    puts them back instead of leaving half a reset."""
    import uuid
    folder = folder or state.folder()
    data = policy.load(folder)  # validate before deleting anything
    if not isinstance(data.get("dashboard", {}), dict):
        data["dashboard"] = {}
    for name in FOLDERS:
        if (folder / name).is_symlink():
            raise ValueError(f"{name} is a link, not a local folder; nothing was reset.")
    backups = folder / "writer" / "backups"
    backups.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = None
    for counter in range(1, 10000):  # two resets in one second keep both copies
        candidate = backups / (f"reset-{stamp}" if counter == 1
                               else f"reset-{stamp}-{counter}")
        try:
            candidate.mkdir(mode=0o700)
            backup = candidate
            break
        except FileExistsError:
            continue
    if backup is None:
        raise ValueError("Too many reset backups with that name.")
    database = folder / "profile.db"
    removed = {}
    # closed at once: `with sqlite3.connect()` only commits, and Windows keeps an open file
    with closing(sqlite3.connect(database)) as source, \
            closing(sqlite3.connect(backup / "profile.db")) as copy:
        source.backup(copy)  # a consistent copy, the write-ahead log included
    with closing(sqlite3.connect(
            f"file:{(backup / 'profile.db').as_posix()}?mode=ro", uri=True)) as check:
        if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("The reset backup did not verify; nothing was deleted.")
    for name in FILES:
        if (folder / name).is_file() and not (folder / name).is_symlink():
            shutil.copy2(folder / name, backup / name)
    for name in FOLDERS:
        if (folder / name).is_dir():
            shutil.copytree(folder / name, backup / name, symlinks=True)
    (backup / "policy.json").write_text(json.dumps(data, indent=2), "utf-8")

    staging = folder / f".reset-staging-{uuid.uuid4().hex[:12]}"
    staging.mkdir(mode=0o700)
    moved = []
    try:
        for name in (*FILES, *FOLDERS):
            source = folder / name
            if source.exists() or source.is_symlink():
                source.rename(staging / name)
                moved.append(name)
        connection = sqlite3.connect(database)
        try:
            connection.execute("PRAGMA foreign_keys = OFF")
            present = {row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
            with connection:  # one transaction: every table or none
                for table in TABLES:
                    if table in present:
                        removed[table] = connection.execute(
                            f"DELETE FROM {table}").rowcount  # noqa: S608
                if "mail_seen" in present:  # replies stay seen, unlinked from deleted jobs
                    connection.execute(
                        "UPDATE mail_seen SET application_id=NULL "
                        "WHERE application_id IS NOT NULL")
            try:
                connection.execute("VACUUM")
            except sqlite3.Error as error:
                # the reset itself already committed
                log.warning("vacuum after reset failed: %s", error)
        finally:
            connection.close()
        dashboard = data.get("dashboard", {})
        for marker in ("jobs_since", "activity_since"):
            dashboard.pop(marker, None)
        policy.save(folder, data)
    except BaseException:
        for name in moved:  # put everything back: no half-reset
            target = folder / name
            if not target.exists():
                (staging / name).rename(target)
        shutil.rmtree(staging, ignore_errors=True)
        raise
    shutil.rmtree(staging, ignore_errors=True)
    for name in FOLDERS:
        (folder / name).mkdir(mode=0o700, exist_ok=True)
    calls = data_root() / ".ai-calls"
    if calls.is_dir() and not calls.is_symlink():
        shutil.rmtree(calls, ignore_errors=True)
    return {"removed": removed, "backup": str(backup)}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if running():
        print("Visaly is running. Close it first (its window, or stop it), then run this again.")
        return 2
    folder = state.folder()
    if "--yes" not in argv:
        print(f"This deletes every found job, application and task for {folder.name}, after a "
              "copy in writer/backups. Run again with --yes to go ahead.")
        return 1
    result = reset(folder)
    for table, count in result["removed"].items():
        print(f"  {table}: {count} deleted")
    print(f"Done. The copy is in {result['backup']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
