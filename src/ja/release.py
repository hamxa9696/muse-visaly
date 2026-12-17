"""Release and rollback safety (Bit 28).

- A verified backup is taken before any schema migration (db.py).
- `health` refuses a broken start with a plain reason: data newer
  than the code, a corrupt database, missing migrations or bundle.
- `restore` puts a backup back, keeping the current database as a
  pre-restore copy first, so a restore is itself reversible.
- `manifest`/`verify` give release files SHA-256 checksums. There is
  no signing-key infrastructure, so this is integrity against
  corruption and accidental tampering, not publisher authentication;
  that limit is stated in docs/RELEASE.md, not hidden.
"""
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote

from . import db


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _db_facts(path):
    connection = sqlite3.connect(
        f"file:{quote(Path(path).resolve().as_posix())}?mode=ro", uri=True)
    try:
        return (connection.execute("PRAGMA integrity_check").fetchone()[0],
                connection.execute("PRAGMA user_version").fetchone()[0])
    finally:
        connection.close()


def health(folder=None):
    """List of (ok, plain message). Any False means: do not start."""
    checks = []
    checks.append((sys.version_info >= (3, 11),
                   f"Python {sys.version.split()[0]}"
                   + ("" if sys.version_info >= (3, 11)
                      else " — Visaly needs Python 3.11 or later")))
    from importlib.resources import files
    missing = [name for name in db.MIGRATIONS
               if not files("ja").joinpath("migrations", name).is_file()]
    checks.append((not missing,
                   "All data-format upgrades are present" if not missing
                   else f"Missing upgrade files: {', '.join(missing)} — "
                        "reinstall Visaly; your data is untouched"))
    bundle = Path(__file__).parent / "web" / "static" / "index.html"
    checks.append((bundle.is_file(),
                   "Dashboard files are present" if bundle.is_file()
                   else "Dashboard files are missing — reinstall Visaly; "
                        "your data is untouched"))
    if folder is not None:
        path = Path(folder) / "profile.db"
        if not path.is_file():
            checks.append((True, "No candidate data yet (first run)"))
        else:
            try:
                integrity, version = _db_facts(path)
            except sqlite3.Error as error:
                checks.append((False, f"Your data file cannot be read "
                                      f"({error}). Restore a backup with: "
                                      "ja release restore <backup file>"))
                return checks
            checks.append((integrity == "ok",
                           "Your data passes its integrity check"
                           if integrity == "ok" else
                           "Your data file is damaged. Restore a backup "
                           "with: ja release restore <backup file>"))
            if version > db.SCHEMA_VERSION:
                checks.append((False,
                               "Your data was made by a newer Visaly "
                               f"(format {version}, this copy understands "
                               f"{db.SCHEMA_VERSION}). Update Visaly, or "
                               "restore the pre-upgrade backup. Nothing "
                               "was changed."))
            elif version < db.SCHEMA_VERSION:
                checks.append((True,
                               f"Data format {version} will upgrade to "
                               f"{db.SCHEMA_VERSION}; a verified backup is "
                               "taken first, automatically"))
            else:
                checks.append((True, f"Data format {version} is current"))
    return checks


def healthy(folder=None):
    return all(ok for ok, _ in health(folder))


def list_backups(folder):
    backups = Path(folder) / "backups"
    if not backups.is_dir():
        return []
    out = []
    for path in sorted(backups.glob("profile-v*.db")):
        entry = {"file": str(path)}
        sidecar = path.with_suffix(".json")
        if sidecar.is_file():
            try:
                entry.update(json.loads(sidecar.read_text("utf-8")))
            except (ValueError, OSError):
                entry["manifest"] = "unreadable"
            entry["file"] = str(path)
        out.append(entry)
    return out


def restore(folder, backup):
    """Put a verified backup back. The current database is kept as a
    pre-restore copy first, so this can itself be undone."""
    folder, backup = Path(folder), Path(backup)
    if backup.is_symlink() or not backup.is_file():
        raise ValueError("That backup file does not exist.")
    sidecar = backup.with_suffix(".json")
    if sidecar.is_file():
        try:
            manifest = json.loads(sidecar.read_text("utf-8"))
        except (ValueError, OSError) as error:
            raise ValueError("The backup's record is unreadable; "
                             "nothing was restored.") from error
        if manifest.get("sha256") != _sha256(backup):
            raise ValueError("The backup file does not match its "
                             "recorded checksum, so it may be damaged. "
                             "Nothing was restored.")
    try:
        integrity, version = _db_facts(backup)
    except sqlite3.Error as error:
        raise ValueError(f"That backup cannot be read ({error}); "
                         "nothing was restored.") from error
    if integrity != "ok":
        raise ValueError("That backup is damaged; nothing was restored.")
    if version > db.SCHEMA_VERSION:
        raise ValueError(
            f"That backup uses data format {version}, newer than this "
            f"Visaly understands ({db.SCHEMA_VERSION}). Update Visaly "
            "first; nothing was restored.")
    current = folder / "profile.db"
    kept = None
    if current.is_file():
        _, current_version = _db_facts(current)
        connection = sqlite3.connect(current)
        try:
            kept = db.backup_database(connection, folder, current_version,
                                      db.SCHEMA_VERSION)
        finally:
            connection.close()
        kept = kept.rename(kept.with_name(
            kept.name.replace("before-v", "pre-restore-before-v")))
    staging = folder / "profile.db.restore-tmp"
    shutil.copyfile(backup, staging)
    os.chmod(staging, 0o600)
    for suffix in ("-wal", "-shm"):
        Path(str(current) + suffix).unlink(missing_ok=True)
    os.replace(staging, current)
    return {"restored": str(backup), "schema_version": version,
            "previous_kept_as": str(kept) if kept else None}


def manifest(root, names=None):
    """SHA-256 manifest for release files (integrity, not signing)."""
    root = Path(root)
    if names is None:
        names = sorted(str(p.relative_to(root)) for p in root.rglob("*")
                       if p.is_file() and ".venv" not in p.parts
                       and "__pycache__" not in p.parts
                       and ".git" not in p.parts)
    return {name: _sha256(root / name) for name in names}


def verify(root, expected):
    """Compare files under root with a manifest; plain report."""
    root = Path(root)
    problems = []
    for name, digest in sorted(expected.items()):
        path = root / name
        if not path.is_file():
            problems.append(f"missing: {name}")
        elif _sha256(path) != digest:
            problems.append(f"changed: {name}")
    return problems
