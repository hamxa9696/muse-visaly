"""Bit 33: bundled form database ships to every user, Mac and Windows."""
import json
import tempfile
import unittest
from pathlib import Path

from ja import formdb, structure
from ja.db import transaction

ROOT = Path(__file__).resolve().parent.parent


class FormDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        with transaction(self.folder, create=True):
            pass

    def tearDown(self):
        self.tmp.cleanup()

    def test_shipped_pack_is_structure_only_and_valid(self):
        pack = formdb.load_bundled()
        self.assertEqual(pack["database_version"], formdb.DATABASE_VERSION)
        self.assertGreaterEqual(len(pack["entries"]), 90)
        kinds = {e["kind"] for e in pack["entries"]}
        self.assertIn("question_kind", kinds)
        self.assertIn("kit_driver", kinds)
        text = json.dumps(pack)
        self.assertNotIn("@", text.replace("2026-12-17", ""))
        for entry in pack["entries"]:
            self.assertIsNotNone(structure._clean_entry(entry))
            if entry["kind"] == "question_kind":
                self.assertIn(entry["category"], structure.SAFE_CATEGORIES)

    def test_seed_generation_is_reproducible(self):
        again = formdb.build_seed(ROOT)
        shipped = json.loads(formdb.PACK_FILE.read_text("utf-8"))
        self.assertEqual(again, shipped)

    def test_first_run_imports_and_is_idempotent(self):
        first = formdb.ensure_current(self.folder)
        self.assertEqual(first["version"], formdb.DATABASE_VERSION)
        self.assertGreater(first["imported"], 90)
        self.assertEqual(structure.question_category(self.folder, "Full name"),
                         "full_name")
        summary = structure.summary(self.folder)
        self.assertEqual(summary["bundled"], first["imported"])
        second = formdb.ensure_current(self.folder)
        self.assertEqual(second["skipped"], "already current")

    def test_own_learning_wins_over_bundled(self):
        structure.note_question(self.folder, "Full name", "email", ok=True)
        structure.note_question(self.folder, "Full name", "email", ok=True)
        formdb.ensure_current(self.folder)
        self.assertEqual(structure.question_category(self.folder, "Full name"),
                         "email")

    def test_opt_out_deletes_bundled_and_stops_reimport_opt_in_restores(self):
        formdb.ensure_current(self.folder)
        out = formdb.set_opt_out(self.folder, True)
        self.assertGreater(out["forgotten"], 90)
        self.assertIsNone(structure.question_category(self.folder, "Full name"))
        self.assertEqual(formdb.ensure_current(self.folder)["skipped"], "opted out")
        back = formdb.set_opt_out(self.folder, False)
        self.assertGreater(back["imported"], 90)
        self.assertEqual(structure.question_category(self.folder, "Full name"),
                         "full_name")

    def test_tampered_or_poisoned_pack_refused(self):
        pack = formdb.load_bundled()
        pack["entries"][0] = {**pack["entries"][0], "answer": "secret@example.com"}
        path = self.folder / "bad.json"
        path.write_text(json.dumps(pack), "utf-8")
        with self.assertRaises(ValueError):
            formdb.load_bundled(path)
        pack = formdb.load_bundled()
        pack["checksum"] = "0" * 64
        path.write_text(json.dumps(pack), "utf-8")
        with self.assertRaises(ValueError):
            formdb.load_bundled(path)

    def test_bundled_never_exported_and_quarantines_on_first_failure(self):
        formdb.ensure_current(self.folder)
        structure.set_sharing(self.folder, True)
        self.assertEqual(structure.export_pack(self.folder)["entries"], [])
        structure.note_question(self.folder, "Full name", "full_name", ok=False)
        self.assertIsNone(structure.question_category(self.folder, "Full name"))

    def test_newer_version_updates_older_install(self):
        formdb.ensure_current(self.folder)
        from ja import policy
        data = policy.load(self.folder)
        data["form_database"]["version"] = 0
        policy.save(self.folder, data)
        again = formdb.ensure_current(self.folder)
        self.assertEqual(again["version"], formdb.DATABASE_VERSION)
        self.assertEqual(formdb.status(self.folder)["installed_version"],
                         formdb.DATABASE_VERSION)

    def test_same_file_ships_on_both_systems(self):
        pyproject = (ROOT / "pyproject.toml").read_text("utf-8")
        self.assertIn("form_database.json", pyproject)
        self.assertTrue((ROOT / "scripts/build_form_database.py").is_file())


if __name__ == "__main__":
    unittest.main()
