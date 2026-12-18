"""Bit 28: release/rollback safety."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja import db, release


def make_db(folder, version, rows=()):
    folder.mkdir(parents=True, exist_ok=True)
    if version in (db.SCHEMA_VERSION - 1, db.SCHEMA_VERSION):
        # A real database (wound back one version when asked), so the
        # last migration can genuinely re-run over candidate data and
        # a current database really has its tables: a file claiming
        # the current version without them is partial, not healthy
        # (pinned in test_round2_a).
        with db.transaction(folder, create=True):
            pass
        connection = sqlite3.connect(folder / "profile.db")
        connection.execute("CREATE TABLE t (x TEXT)")
        for row in rows:
            connection.execute("INSERT INTO t VALUES (?)", (row,))
        connection.execute(f"PRAGMA user_version = {version}")
        connection.commit()
        connection.close()
        return
    connection = sqlite3.connect(folder / "profile.db")
    connection.execute("CREATE TABLE t (x TEXT)")
    for row in rows:
        connection.execute("INSERT INTO t VALUES (?)", (row,))
    connection.execute(f"PRAGMA user_version = {version}")
    connection.commit()
    connection.close()


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "candidate"

    def tearDown(self):
        self.tmp.cleanup()

    def test_backup_before_migration_and_restore(self):
        # A database at an old schema with candidate data in a table
        # the migrations do not touch: upgrading must back it up first.
        make_db(self.folder, db.SCHEMA_VERSION - 1, rows=["keep me"])
        with db.transaction(self.folder) as connection:
            version = connection.execute(
                "PRAGMA user_version").fetchone()[0]
        self.assertEqual(version, db.SCHEMA_VERSION)
        backups = release.list_backups(self.folder)
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0]["schema_version"],
                         db.SCHEMA_VERSION - 1)
        # Damage the live database content, then restore the backup.
        connection = sqlite3.connect(self.folder / "profile.db")
        connection.execute("DELETE FROM t")
        connection.commit()
        connection.close()
        result = release.restore(self.folder, Path(backups[0]["file"]))
        self.assertEqual(result["schema_version"], db.SCHEMA_VERSION - 1)
        self.assertTrue(result["previous_kept_as"])
        connection = sqlite3.connect(self.folder / "profile.db")
        self.assertEqual(connection.execute(
            "SELECT x FROM t").fetchall(), [("keep me",)])
        connection.close()

    def test_backup_failure_refuses_migration(self):
        make_db(self.folder, db.SCHEMA_VERSION - 1)
        with mock.patch.object(db, "backup_database",
                               side_effect=ValueError("no backup")):
            with self.assertRaises(ValueError):
                with db.transaction(self.folder):
                    pass
        connection = sqlite3.connect(self.folder / "profile.db")
        self.assertEqual(connection.execute(
            "PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION - 1)
        connection.close()

    def test_interrupted_migration_rolls_back(self):
        make_db(self.folder, db.SCHEMA_VERSION - 1, rows=["still here"])
        class BadMigration:
            def joinpath(self, *parts):
                class _F:
                    def read_text(self, encoding):
                        return "CREATE TABLE boom (x); THIS IS NOT SQL;"
                    def is_file(self):
                        return True
                return _F()
        with mock.patch.object(db, "files", lambda pkg: BadMigration()):
            with self.assertRaises(sqlite3.Error):
                with db.transaction(self.folder):
                    pass
        connection = sqlite3.connect(self.folder / "profile.db")
        self.assertEqual(connection.execute(
            "PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION - 1)
        self.assertEqual(connection.execute(
            "SELECT x FROM t").fetchall(), [("still here",)])
        connection.close()
        # And the pre-migration backup exists for the way back.
        self.assertEqual(len(release.list_backups(self.folder)), 1)

    def test_health_refuses_newer_data_and_corruption(self):
        make_db(self.folder, db.SCHEMA_VERSION + 5)
        checks = release.health(self.folder)
        self.assertFalse(all(ok for ok, _ in checks))
        self.assertTrue(any("newer" in msg for ok, msg in checks if not ok))
        with self.assertRaises(ValueError) as caught:
            with db.transaction(self.folder):
                pass
        self.assertIn("newer version", str(caught.exception))
        # Corrupt file
        (self.folder / "profile.db").write_bytes(b"not a database at all")
        checks = release.health(self.folder)
        self.assertFalse(all(ok for ok, _ in checks))

    def test_health_ok_current_and_first_run(self):
        self.assertTrue(release.healthy(self.folder))  # no data yet
        make_db(self.folder, db.SCHEMA_VERSION)
        self.assertTrue(release.healthy(self.folder))

    def test_restore_refuses_tampered_backup(self):
        make_db(self.folder, db.SCHEMA_VERSION - 1, rows=["x"])
        with db.transaction(self.folder):
            pass
        backup = Path(release.list_backups(self.folder)[0]["file"])
        data = bytearray(backup.read_bytes())
        data[-1] ^= 0xFF
        backup.write_bytes(bytes(data))
        with self.assertRaises(ValueError) as caught:
            release.restore(self.folder, backup)
        self.assertIn("checksum", str(caught.exception))

    def test_manifest_and_verify(self):
        root = Path(self.tmp.name) / "tree"
        (root / "sub").mkdir(parents=True)
        (root / "a.txt").write_text("alpha", encoding="utf-8")
        (root / "sub" / "b.txt").write_text("beta", encoding="utf-8")
        sums = release.manifest(root)
        self.assertEqual(set(sums), {"a.txt", "sub/b.txt"})
        self.assertEqual(release.verify(root, sums), [])
        (root / "a.txt").write_text("changed", encoding="utf-8")
        (root / "sub" / "b.txt").unlink()
        problems = release.verify(root, sums)
        self.assertEqual(len(problems), 2)

    def test_manifest_excludes_caches_deps_and_itself_and_verify_names_extras(self):
        root = Path(self.tmp.name) / "tree"
        for name in ("a.txt", "SHA256SUMS.json", "SHA256SUMS",
                     "node_modules/pkg/index.js", "web/node_modules/x.js",
                     "__pycache__/a.pyc", ".ruff_cache/x", ".pytest_cache/x",
                     ".venv/lib/x.py", "src/__pycache__/b.pyc",
                     "web/tsconfig.tsbuildinfo", ".DS_Store"):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x", encoding="utf-8")
        sums = release.manifest(root)
        self.assertEqual(set(sums), {"a.txt"})
        # the checksum file and the caches are not "extras" either
        self.assertEqual(release.verify(root, sums), [])
        (root / "added.txt").write_text("new", encoding="utf-8")
        self.assertEqual(release.verify(root, sums), ["extra: added.txt"])

    def test_backups_pruned(self):
        make_db(self.folder, 1)
        connection = sqlite3.connect(self.folder / "profile.db")
        for _ in range(db.BACKUPS_KEPT + 3):
            db.backup_database(connection, self.folder, 1, 2)
        connection.close()
        self.assertLessEqual(len(release.list_backups(self.folder)),
                             db.BACKUPS_KEPT)


if __name__ == "__main__":
    unittest.main()
