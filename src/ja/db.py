import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote

SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

MIGRATIONS = (
    "0001_init.sql", "0002_workflow.sql", "0003_role_family.sql",
    "0004_submissions.sql", "0005_autonomy.sql", "0006_mail.sql",
    "0007_web.sql", "0008_forms.sql", "0009_call_times.sql",
    "0010_form_episodes.sql", "0011_fill_sessions.sql",
    "0012_fill_ledger.sql", "0013_fill_steps.sql",
    "0014_structure_learning.sql", "0015_live_proof.sql",
    "0016_candidate_lessons.sql", "0017_bundled_form_database.sql",
)
SCHEMA_VERSION = len(MIGRATIONS)
BACKUPS_KEPT = 5
_UMASK_LOCK = threading.RLock()  # umask is process-global: borrow it briefly, alone

# Tables each schema version must contain (cumulative, from the
# migrations). A database claiming a version without its tables is
# partial/corrupt: refusing plainly beats crashing later with
# "no such table" or reporting healthy.
_TABLES_BY_VERSION = (
    frozenset({"profile_revisions", "jobs", "applications", "tasks",
               "token_ledger"}),
    frozenset({"board_fetches", "board_limits", "vacancies",
               "application_outcomes"}),
    frozenset(),
    frozenset({"submission_attempts"}),
    frozenset({"agent_calls", "run_events"}),
    frozenset({"mail_cursor", "mail_seen"}),
    frozenset({"web_tasks", "sentence_feedback", "chat_messages",
               "saved_jobs"}),
    frozenset({"form_sites", "form_questions", "form_question_sites",
               "form_visits", "form_issues"}),
    frozenset(),
    frozenset({"form_runs", "field_events"}),
    frozenset({"fill_sessions"}),
    frozenset(),
    frozenset(),
    frozenset({"structure_learning"}),
    frozenset({"live_proof_runs"}),
    frozenset(),
    frozenset(),
)


def expected_tables(version):
    """Sentinel tables a database at `version` must contain."""
    tables = frozenset()
    for added in _TABLES_BY_VERSION[:max(0, version)]:
        tables |= added
    return tables


def schema_problem(version, tables):
    """Plain-words problem with a database's version/tables, or None."""
    if version < 0:
        return ("Your Visaly data file is damaged (its data format is "
                f"{version}). Nothing was changed. Restore a backup with: "
                "ja release restore <backup file>")
    if version == 0:
        if expected_tables(SCHEMA_VERSION) & set(tables):
            return ("Your Visaly data file is incomplete (it has tables "
                    "but no data-format version). Nothing was changed. "
                    "Restore a backup with: ja release restore <backup file>")
        return None
    missing = expected_tables(version) - set(tables)
    if missing:
        return ("Your Visaly data file is incomplete (missing "
                f"{', '.join(sorted(missing))}). Nothing was changed. "
                "Restore a backup with: ja release restore <backup file>")
    return None


def _tables(connection):
    return {row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'")}


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def backup_database(connection, folder, from_version, to_version):
    """Verified copy of profile.db before a migration (Bit 28).

    Owner-only, integrity-checked, with a hash manifest beside it.
    Raises plainly on any failure so the migration never starts
    without a way back. Keeps the newest BACKUPS_KEPT backups."""
    import datetime
    backups = folder / "backups"
    backups.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    name = f"profile-v{from_version}-before-v{to_version}-{stamp}.db"
    target = backups / name
    counter = 1
    while target.exists():
        counter += 1
        target = backups / f"{name[:-3]}-{counter}.db"
    try:
        dest = sqlite3.connect(target)
        try:
            connection.backup(dest)
        finally:
            dest.close()
        os.chmod(target, 0o600)
        check = sqlite3.connect(f"file:{quote(target.resolve().as_posix())}?mode=ro", uri=True)
        try:
            ok = check.execute("PRAGMA integrity_check").fetchone()[0]
            version = check.execute("PRAGMA user_version").fetchone()[0]
        finally:
            check.close()
        if ok != "ok" or version != from_version:
            raise ValueError("backup did not verify")
        manifest = {"file": target.name, "schema_version": from_version,
                    "before_schema_version": to_version,
                    "sha256": _sha256(target), "bytes": target.stat().st_size}
        sidecar = target.with_suffix(".json")
        sidecar.write_text(json.dumps(manifest, indent=2), "utf-8")
        os.chmod(sidecar, 0o600)
    except Exception as error:
        target.unlink(missing_ok=True)
        target.with_suffix(".json").unlink(missing_ok=True)
        raise ValueError(
            "Visaly could not make a verified backup of your data, so it "
            "did not upgrade anything. Free some disk space and try again; "
            f"your data is unchanged. ({error})") from error
    old = sorted(backups.glob("profile-v*.db"), key=lambda f: f.stat().st_mtime)
    for stale in old[:-BACKUPS_KEPT]:
        stale.unlink(missing_ok=True)
        stale.with_suffix(".json").unlink(missing_ok=True)
    return target


def data_root():
    return Path(os.environ.get("JA_DATA_HOME", "~/job-apply-data")).expanduser()


def candidate_root(candidate, *, create=False):
    if not candidate or len(candidate) > 64 or not SLUG.fullmatch(candidate):
        raise ValueError("Provide a candidate ID using lowercase letters, digits and hyphens.")
    root = data_root()
    candidates = root / "candidates"
    folder = candidates / candidate
    for path in (root, candidates, folder):
        if path.is_symlink():
            raise ValueError(f"Candidate data directories must be local paths: {path}")
        if create:
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
        elif not path.is_dir():
            raise ValueError(f"Candidate {candidate} has no local profile.")
    return folder


@contextmanager
def transaction(folder, *, create=False):
    path = folder / "profile.db"
    if path.is_symlink() or (not create and not path.is_file()):
        raise ValueError("Candidate database is unavailable.")
    # The umask is borrowed only to create/open the database files,
    # under a lock, and restored before the caller's work runs: held
    # for the whole transaction it raced every other thread (their
    # files created owner-only, or this restore landing mid-borrow).
    with _UMASK_LOCK:
        previous = os.umask(0o077)
        try:
            connection = sqlite3.connect(path, timeout=60, isolation_level=None)
        finally:
            os.umask(previous)
    if True:
        try:
            connection.row_factory = sqlite3.Row
            try:
                connection.execute("PRAGMA foreign_keys = ON")
                connection.execute("PRAGMA journal_mode = WAL")
            except sqlite3.DatabaseError as error:
                raise ValueError(
                    "Your Visaly data file cannot be read (it is damaged "
                    "or not a Visaly database). Nothing was changed. "
                    "Restore a backup with: ja release restore "
                    f"<backup file> ({error})") from error
            # Take the write lock first, then read the version: two processes
            # starting together must not both migrate from the same stale
            # version (the second would re-run migrations the first applied).
            try:
                connection.execute("BEGIN IMMEDIATE")
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                tables = _tables(connection)
            except sqlite3.DatabaseError as error:
                raise ValueError(
                    "Your Visaly data file cannot be read (it is damaged "
                    "or not a Visaly database). Nothing was changed. "
                    "Restore a backup with: ja release restore "
                    f"<backup file> ({error})") from error
            problem = schema_problem(version, tables) \
                if version <= SCHEMA_VERSION else None
            if problem:
                raise ValueError(problem)
            if version > SCHEMA_VERSION:
                raise ValueError(
                    "Your Visaly data was made by a newer version of Visaly "
                    f"(data format {version}, this copy understands "
                    f"{SCHEMA_VERSION}). Nothing was changed. Update Visaly, "
                    "or restore the backup taken before the upgrade with: "
                    "ja release restore <backup file>")
            # Bit 28: verified backup first; failure refuses migration.
            # connection.backup() cannot run inside the write transaction
            # (it waits on its own lock), so release, back up, re-take the
            # lock and re-read the version: if another process migrated
            # meanwhile, its version is what we see and we do not re-run.
            while 0 < version < SCHEMA_VERSION:
                connection.execute("ROLLBACK")
                backup_database(connection, folder, version, SCHEMA_VERSION)
                connection.execute("BEGIN IMMEDIATE")
                again = connection.execute("PRAGMA user_version").fetchone()[0]
                if again == version:
                    break
                version = again
                if version > SCHEMA_VERSION:
                    raise ValueError(
                        "Your Visaly data was made by a newer version of Visaly "
                        f"(data format {version}, this copy understands "
                        f"{SCHEMA_VERSION}). Nothing was changed. Update Visaly, "
                        "or restore the backup taken before the upgrade with: "
                        "ja release restore <backup file>")
            for number, filename in enumerate(MIGRATIONS[version:], start=version + 1):
                migration = files("ja").joinpath("migrations", filename).read_text("utf-8")
                for statement in migration.split(";"):
                    if statement.strip():
                        connection.execute(statement)
                connection.execute(f"PRAGMA user_version = {number}")
            for suffix in ("", "-wal", "-shm"):
                try:
                    os.chmod(str(path) + suffix, 0o600)
                except OSError:
                    pass
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()


@contextmanager
def reading(folder):
    """Read only: never waits for (or holds) the writer's lock, so a page that only shows data
    is not held up while a job search saves what it found (the database keeps a write-ahead
    log, so readers see the last saved state)."""
    path = folder / "profile.db"
    if path.is_symlink() or not path.is_file():
        raise ValueError("Candidate database is unavailable.")
    connection = sqlite3.connect(f"file:{quote(path.resolve().as_posix())}?mode=ro", uri=True,
                                 timeout=60)
    try:
        connection.row_factory = sqlite3.Row
        try:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            tables = _tables(connection)
        except sqlite3.DatabaseError as error:
            raise ValueError(
                "Your Visaly data file cannot be read (it is damaged or "
                "not a Visaly database). Nothing was changed. Restore a "
                f"backup with: ja release restore <backup file> ({error})"
            ) from error
        problem = schema_problem(version, tables) \
            if version <= SCHEMA_VERSION else None
        if problem:
            raise ValueError(problem)
        yield connection
    finally:
        connection.close()


class Busy(RuntimeError):
    """Another Rolecraft process is changing candidate data."""


def _lock_now(handle):
    """Take the lock file without waiting: BlockingIOError when another process holds it.
    flock on macOS and Linux; on Windows a lock on the file's first byte (msvcrt), which
    Windows also releases when the process exits."""
    if sys.platform == "win32":
        import msvcrt  # noqa: PLC0415

        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise BlockingIOError(str(error)) from error
        return
    import fcntl  # noqa: PLC0415

    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def exclusive():
    """One writer at a time across agents and the scheduler (released when the process exits)."""
    root = data_root()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = open(root / ".rolecraft.lock", "a+")  # noqa: SIM115
    try:
        try:
            _lock_now(handle)
        except BlockingIOError as error:
            raise Busy(
                "Another Rolecraft run is already working (another chat, agent or the schedule). "
                "Wait for it to finish, then try again."
            ) from error
        yield
    finally:
        handle.close()
