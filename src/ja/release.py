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

from . import db, desktop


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
                connection.execute("PRAGMA user_version").fetchone()[0],
                {row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'")})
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
                integrity, version, tables = _db_facts(path)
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
            problem = db.schema_problem(version, tables) \
                if version <= db.SCHEMA_VERSION else None
            if problem:
                checks.append((False, problem))
                return checks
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
        if sidecar.is_file() and not sidecar.is_symlink():
            try:
                manifest = json.loads(sidecar.read_text("utf-8"))
                if isinstance(manifest, dict):
                    entry.update(manifest)
                else:
                    entry["manifest"] = "unreadable"
            except (ValueError, OSError):
                entry["manifest"] = "unreadable"
            entry["file"] = str(path)
        out.append(entry)
    return out


def _unique(path):
    """path, or path with -2, -3... until the name is free (never overwrite)."""
    if not path.exists() and not path.is_symlink():
        return path
    for counter in range(2, 10000):
        candidate = path.with_name(f"{path.stem}-{counter}{path.suffix}")
        if not candidate.exists() and not candidate.is_symlink():
            return candidate
    raise ValueError("Too many backup files with that name.")


def _keep_current(folder, current):
    """Keep the current database as a pre-restore copy, even when it is the
    corrupt file the restore is meant to replace: a verified sqlite backup
    when it can be read, a raw byte copy (with its write-ahead log) when it
    cannot. Returns the kept path, or None when there is no current file."""
    if current.is_symlink():
        raise ValueError("The current data file is a link, not a local file; "
                         "nothing was restored.")
    if not current.is_file():
        return None
    try:
        integrity, current_version, _tables = _db_facts(current)
        if integrity != "ok":
            raise ValueError("current database is damaged")
        connection = sqlite3.connect(current)
        try:
            kept = db.backup_database(connection, folder, current_version,
                                      db.SCHEMA_VERSION)
        finally:
            connection.close()
    except (sqlite3.Error, ValueError, OSError):
        # Corrupt current database: the raw bytes are still the only copy of
        # whatever can be salvaged, so keep them exactly as they are.
        backups = folder / "backups"
        backups.mkdir(mode=0o700, parents=True, exist_ok=True)
        import datetime
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        kept = _unique(backups / f"profile-corrupt-pre-restore-{stamp}.db")
        shutil.copyfile(current, kept)
        os.chmod(kept, 0o600)
        for suffix in ("-wal", "-shm"):
            side = Path(str(current) + suffix)
            if side.is_file() and not side.is_symlink():
                shutil.copyfile(side, Path(str(kept) + suffix))
                os.chmod(Path(str(kept) + suffix), 0o600)
        manifest = {"file": kept.name, "schema_version": None,
                    "before_schema_version": db.SCHEMA_VERSION,
                    "sha256": _sha256(kept), "bytes": kept.stat().st_size,
                    "note": "raw copy of a damaged database, kept before restore"}
        sidecar = kept.with_suffix(".json")
        sidecar.write_text(json.dumps(manifest, indent=2), "utf-8")
        os.chmod(sidecar, 0o600)
        return kept
    # Rename the backup and its manifest together, to a free name, and keep
    # the manifest's own record of the filename true.
    renamed = _unique(kept.with_name(
        kept.name.replace("before-v", "pre-restore-before-v")))
    if renamed != kept:
        sidecar = kept.with_suffix(".json")
        desktop.replace(kept, renamed)
        if sidecar.is_file():
            try:
                manifest = json.loads(sidecar.read_text("utf-8"))
                if isinstance(manifest, dict):
                    manifest["file"] = renamed.name
                    sidecar.write_text(json.dumps(manifest, indent=2), "utf-8")
            except (ValueError, OSError):
                pass
            desktop.replace(sidecar, renamed.with_suffix(".json"))
    return renamed


def restore(folder, backup):
    """Put a verified backup back. The current database is kept as a
    pre-restore copy first, so this can itself be undone."""
    folder, backup = Path(folder), Path(backup)
    if backup.is_symlink() or not backup.is_file():
        raise ValueError("That backup file does not exist.")
    sidecar = backup.with_suffix(".json")
    if sidecar.is_file() and not sidecar.is_symlink():
        try:
            manifest = json.loads(sidecar.read_text("utf-8"))
        except (ValueError, OSError) as error:
            raise ValueError("The backup's record is unreadable; "
                             "nothing was restored.") from error
        if not isinstance(manifest, dict) or manifest.get("sha256") != _sha256(backup):
            raise ValueError("The backup file does not match its "
                             "recorded checksum, so it may be damaged. "
                             "Nothing was restored.")
    try:
        integrity, version, tables = _db_facts(backup)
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
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Stage the source first: keeping the current database makes a new
    # backup, whose pruning of old backups must never delete the very
    # backup being restored (it is often the oldest one in the folder).
    staging = folder / "profile.db.restore-tmp"
    if staging.is_symlink():
        staging.unlink()
    shutil.copyfile(backup, staging)
    os.chmod(staging, 0o600)
    try:
        if _sha256(staging) != _sha256(backup):
            raise ValueError("The backup could not be copied faithfully; "
                             "nothing was restored.")
        kept = _keep_current(folder, folder / "profile.db")
    except BaseException:
        staging.unlink(missing_ok=True)
        raise
    current = folder / "profile.db"
    for suffix in ("-wal", "-shm"):
        Path(str(current) + suffix).unlink(missing_ok=True)
    desktop.replace(staging, current)
    return {"restored": str(backup), "schema_version": version,
            "previous_kept_as": str(kept) if kept else None}


# Never release files: environments, dependency trees, caches and the
# manifest itself (a checksum file cannot checksum itself, and a stale
# SHA256SUMS from an earlier run must not poison the next one).
_EXCLUDED_PARTS = {".git", ".venv", "node_modules", "__pycache__",
                   ".pytest_cache", ".ruff_cache", ".mypy_cache", ".tox",
                   ".cache", "htmlcov"}
_EXCLUDED_NAMES = {"SHA256SUMS", "SHA256SUMS.json", ".DS_Store", ".coverage"}
_EXCLUDED_SUFFIXES = (".pyc", ".pyo", ".tsbuildinfo")


def _release_files(root):
    """Release files under root, as sorted POSIX-style relative names
    (the same manifest on Windows and Mac)."""
    root = Path(root)
    names = []
    for path in root.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(root)
        if _EXCLUDED_PARTS.intersection(relative.parts):
            continue
        if any(part.endswith(".egg-info") for part in relative.parts):
            continue
        if relative.name in _EXCLUDED_NAMES \
                or relative.name.endswith(_EXCLUDED_SUFFIXES):
            continue
        names.append(relative.as_posix())
    return sorted(names)


def manifest(root, names=None):
    """SHA-256 manifest for release files (integrity, not signing)."""
    root = Path(root)
    if names is None:
        names = _release_files(root)
    return {name: _sha256(root / name) for name in names}


def verify(root, expected):
    """Compare files under root with a manifest; plain report.

    Missing and changed files are named, and so are extra release
    files the manifest does not list — an added file is as much a
    difference from the recorded release as a changed one. The same
    exclusions as manifest() apply, so caches, node_modules and the
    SHA256SUMS file itself never count as extras."""
    root = Path(root)
    problems = []
    for name, digest in sorted(expected.items()):
        path = root / name
        if not path.is_file():
            problems.append(f"missing: {name}")
        elif _sha256(path) != digest:
            problems.append(f"changed: {name}")
    for name in _release_files(root):
        if name not in expected:
            problems.append(f"extra: {name}")
    return problems
