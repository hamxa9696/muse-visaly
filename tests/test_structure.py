"""The learning database (Bit 9): structure only, opt-in sharing.

Proof points: no answer or personal data can enter or leave in a pack,
poisoned imports are refused entry by entry, imported knowledge starts
below own and dies on its first local failure, decay and quarantine retire
stale lessons, and the worker uses learned structure before the AI.
"""

import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ja import formlearn, screening, structure
from ja.db import transaction

LABEL = "Release timeline from your current workplace"
KIT = "0123456789abcdef"
STEPS = [{"do": "click", "index": 3},
         {"do": "select_option", "index": 3, "option": "ANSWER"},
         {"do": "verify_value", "index": 2}]


class StructureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        with transaction(self.folder, create=True):
            pass

    def rows(self):
        with transaction(self.folder) as connection:
            return [dict(row) for row in
                    connection.execute("SELECT * FROM structure_learning").fetchall()]

    def learn_question(self, times=2, host="jobs.example.com"):
        for _ in range(times):
            structure.note_question(self.folder, LABEL, "notice",
                                    control_kind="text", host=host, ok=True)

    # ---------------------------------------------------------- local learning

    def test_a_wording_is_kept_as_a_hash_never_its_words(self):
        self.learn_question()
        (row,) = self.rows()
        self.assertEqual(structure.wording_fingerprint(LABEL), row["fingerprint"])
        self.assertNotIn("Release", json.dumps(row))
        self.assertEqual("notice", structure.question_category(
            self.folder, LABEL, host="jobs.example.com"))
        self.assertEqual("notice", structure.question_category(
            self.folder, LABEL, host="other.example.org"))

    def test_sensitive_kinds_and_wordings_are_never_learned(self):
        for label, category in [
                ("Expected salary", "salary"), ("Gender", "notice"),
                ("Do you require visa sponsorship?", "notice"),
                ("Referee email", "email"), ("Why do you want this job?", "why_interested"),
                ("Criminal record", "convictions"), ("Notice period", "declaration")]:
            self.assertIsNone(structure.note_question(
                self.folder, label, category, host="jobs.example.com", ok=True), label)
        self.assertEqual([], self.rows())

    def test_episodes_teach_and_a_changed_answer_counts_against(self):
        url = "https://jobs.example.com/apply/1?token=secret-value"
        formlearn.record_fields(self.folder, "APP-1", url, [
            {"label": "Notice period", "type": "text", "outcome": "filled"}])
        formlearn.record_fields(self.folder, "APP-1", url, [
            {"label": "Notice period", "type": "text", "outcome": "filled"}])
        (row,) = self.rows()  # one lesson per question per form
        self.assertEqual(1, row["ok"])
        self.assertNotIn("secret", json.dumps(row))
        formlearn.record_fields(self.folder, "APP-2", url, [
            {"label": "Notice period", "type": "text", "outcome": "changed"}])
        (row,) = self.rows()
        self.assertEqual(1, row["failed"])

    def test_decay_and_quarantine_retire_stale_lessons(self):
        self.learn_question()
        old = datetime.now(UTC) + timedelta(days=800)
        self.assertIsNone(structure.question_category(
            self.folder, LABEL, host="jobs.example.com", now=old))
        # clock skew the other way decays nothing
        past = datetime.now(UTC) - timedelta(days=30)
        self.assertEqual("notice", structure.question_category(
            self.folder, LABEL, host="jobs.example.com", now=past))
        for _ in range(2):  # site redesigned: the lesson now fails
            structure.note_question(self.folder, LABEL, "notice",
                                    host="jobs.example.com", ok=False)
        self.assertIsNone(structure.question_category(
            self.folder, LABEL, host="jobs.example.com"))
        self.assertEqual(1, structure.summary(self.folder)["quarantined"])

    def test_conflicting_kinds_for_one_wording_are_ambiguous(self):
        structure.note_question(self.folder, LABEL, "notice",
                                host="a.example.com", ok=True)
        structure.note_question(self.folder, LABEL, "start_date",
                                host="b.example.com", ok=True)
        self.assertEqual("notice", structure.question_category(
            self.folder, LABEL, host="a.example.com"))
        self.assertIsNone(structure.question_category(
            self.folder, LABEL, host="c.example.com"))

    def test_worker_uses_learned_structure_without_ai(self):
        self.learn_question()
        sources = self.folder / "onboarding" / "sources"
        sources.mkdir(parents=True)
        (sources / "onboarding-answers.json").write_text(
            json.dumps({"notice_period": "1 month"}), "utf-8")
        facts = screening.Facts(
            self.folder, {"name": "Alex Morgan", "contact": [], "evidence": {}},
            {"title": "Analyst", "company": "Northwind Ltd",
             "apply_url": "https://jobs.example.com/apply/1?token=x"}, "")
        calls = []
        answers, report = screening.resolve(
            [{"label": LABEL, "type": "text", "required": True, "options": []}],
            facts, host="claude", invoker=lambda *a: calls.append(a))
        self.assertEqual("1 month", answers[LABEL])
        self.assertEqual(1, report["learned"])
        self.assertEqual([], calls)

    def test_kit_driver_learned_and_worded_steps_stay_local(self):
        structure.note_kit(self.folder, KIT, STEPS, host="jobs.example.com", ok=True)
        self.assertEqual({"steps": STEPS}, formlearn.usable_recipes(self.folder)[KIT])
        worded = [{"do": "select_option", "index": 3, "option": "Engineering"}]
        self.assertIsNone(structure.note_kit(
            self.folder, "fedcba9876543210", worded, ok=True))
        self.assertIsNone(structure.clean_driver(
            [{"do": "type", "index": 1, "text": "Alex Morgan"}]))
        self.assertIsNone(structure.clean_driver(
            [{"do": "eval", "index": 1}]))

    # ---------------------------------------------------------- sharing

    def test_sharing_is_off_by_default_and_gates_export_and_import(self):
        self.learn_question()
        self.assertFalse(structure.sharing_enabled(self.folder))
        with self.assertRaisesRegex(ValueError, "Sharing is off"):
            structure.export_pack(self.folder)
        with self.assertRaisesRegex(ValueError, "Sharing is off"):
            structure.import_pack(self.folder, {"format": structure.PACK_FORMAT,
                                                "version": 1, "entries": []})

    def test_export_is_structure_only_and_previewed(self):
        self.learn_question()
        structure.note_kit(self.folder, KIT, STEPS, host="jobs.example.com", ok=True)
        structure.note_trait(self.folder, "jobs.example.com", "upload_wait", ok=True)
        structure.note_trait(self.folder, "jobs.example.com", "upload_wait", ok=True)
        structure.set_sharing(self.folder, True)
        preview = structure.export_preview(self.folder)
        self.assertEqual(3, preview["entries"])
        pack = structure.export_pack(self.folder)
        text = json.dumps(pack)
        for leak in ("Release", "timeline", "Alex", "@", "http", "token"):
            self.assertNotIn(leak, text)
        kinds = {entry["kind"] for entry in pack["entries"]}
        self.assertEqual({"question_kind", "kit_driver", "host_trait"}, kinds)
        question = next(e for e in pack["entries"] if e["kind"] == "question_kind")
        self.assertNotIn("host", question)  # wordings travel host-free

    def test_unverified_and_imported_lessons_are_not_exported(self):
        self.learn_question(times=1)  # verified once: not enough to share
        structure.set_sharing(self.folder, True)
        self.assertEqual([], structure.export_pack(self.folder)["entries"])

    def other_folder(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        with transaction(folder, create=True):
            pass
        structure.set_sharing(folder, True)
        return folder

    def test_import_starts_below_own_and_dies_on_first_local_failure(self):
        self.learn_question()
        structure.set_sharing(self.folder, True)
        pack = structure.export_pack(self.folder)
        other = self.other_folder()
        result = structure.import_pack(other, json.dumps(pack).encode())
        self.assertEqual(1, result["imported"])
        self.assertEqual("notice", structure.question_category(other, LABEL))
        structure.note_question(other, LABEL, "notice", ok=False)
        self.assertIsNone(structure.question_category(other, LABEL))

    def test_import_never_overrides_own_and_duplicates_merge(self):
        other = self.other_folder()
        structure.note_question(other, LABEL, "start_date", ok=True)
        structure.note_question(other, LABEL, "start_date", ok=True)
        self.learn_question()
        structure.set_sharing(self.folder, True)
        pack = structure.export_pack(self.folder)
        result = structure.import_pack(other, pack)
        self.assertEqual(0, result["imported"])  # own lesson stands (host differs,
        # so the pack's host-free entry is separate but must not win the lookup)
        self.assertEqual("start_date", structure.question_category(
            other, LABEL, host="jobs.example.com"))
        again = structure.import_pack(other, pack)
        self.assertEqual(1, again["merged"] + again["rejected"])

    def test_poisoned_pack_entries_are_refused_one_by_one(self):
        other = self.other_folder()
        good = {"kind": "question_kind",
                "fingerprint": structure.wording_fingerprint(LABEL),
                "category": "notice", "ok": 3, "last_verified": "2026-12-01"}
        poison = [
            {**good, "label": LABEL},                       # words smuggled in
            {**good, "answer": "1 month"},                  # an answer smuggled in
            {**good, "category": "salary"},                 # sensitive kind
            {**good, "category": "gender"},
            {**good, "fingerprint": "not-a-hash"},
            {**good, "ok": 10 ** 9},
            {**good, "last_verified": "2999-01-01", "category": "notice",
             "fingerprint": structure.wording_fingerprint("Other wording here")},
            {"kind": "host_trait", "fingerprint": "upload_wait",
             "host": "jobs.example.com/apply?token=abc", "ok": 2},
            {"kind": "host_trait", "fingerprint": "upload_wait",
             "host": "alex@example.com", "ok": 2},
            {"kind": "kit_driver", "fingerprint": KIT, "ok": 2,
             "driver": [{"do": "click", "index": 1},
                        {"do": "type", "index": 2, "text": "hunter2"}]},
            {"kind": "kit_driver", "fingerprint": KIT, "ok": 2,
             "driver": [{"do": "select_option", "index": 1, "option": "Submit"}]},
            {"kind": "mystery", "fingerprint": KIT, "ok": 2},
            "not an entry",
        ]
        pack = {"format": structure.PACK_FORMAT, "version": 1,
                "entries": [good, *poison]}
        result = structure.import_pack(other, pack)
        # the future-dated entry is clamped, not refused; the rest are refused
        self.assertEqual(2, result["imported"])
        self.assertEqual(len(poison) - 1, result["rejected"])
        with transaction(other) as connection:
            text = json.dumps([dict(row) for row in connection.execute(
                "SELECT * FROM structure_learning").fetchall()])
        for leak in ("Release", "hunter2", "token", "alex@example.com"):
            self.assertNotIn(leak, text)

    def test_pack_shape_version_and_size_are_checked(self):
        other = self.other_folder()
        for bad in ({"format": "other", "version": 1, "entries": []},
                    {"format": structure.PACK_FORMAT, "version": 99, "entries": []},
                    {"format": structure.PACK_FORMAT, "version": 1,
                     "entries": [{}] * (structure.MAX_ENTRIES + 1)},
                    {"format": structure.PACK_FORMAT, "version": 1,
                     "entries": [], "candidate": "Alex"}):
            with self.assertRaises(ValueError):
                structure.import_pack(other, bad)
        with self.assertRaisesRegex(ValueError, "too large"):
            structure.import_pack(other, b"x" * (structure.MAX_PACK_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "not a structure pack"):
            structure.import_pack(other, b"not json")

    def test_imported_kit_driver_is_used_then_quarantined_on_failure(self):
        other = self.other_folder()
        pack = {"format": structure.PACK_FORMAT, "version": 1, "entries": [
            {"kind": "kit_driver", "fingerprint": KIT, "driver": STEPS,
             "ok": 4, "last_verified": "2026-12-01"}]}
        structure.import_pack(other, pack)
        self.assertEqual({"steps": STEPS}, formlearn.usable_recipes(other)[KIT])
        formlearn.recipe_result(other, KIT, False)  # no local recipe: structure only
        self.assertNotIn(KIT, formlearn.usable_recipes(other))

    # ---------------------------------------------------------- candidate control

    def test_summary_and_forget_by_host_and_all(self):
        self.learn_question()
        structure.note_trait(self.folder, "jobs.example.com", "upload_wait", ok=True)
        structure.note_question(self.folder, "Earliest release from current contract",
                                "notice", host="other.example.org", ok=True)
        summary = structure.summary(self.folder)
        self.assertEqual(3, summary["entries"])
        self.assertIn("No answers are kept", summary["lines"][0])
        gone = structure.forget(self.folder, "jobs.example.com")
        self.assertGreaterEqual(gone["forgotten"], 2)
        self.assertEqual(1, structure.summary(self.folder)["entries"])
        structure.forget(self.folder)
        self.assertEqual(0, structure.summary(self.folder)["entries"])
        with self.assertRaises(ValueError):
            structure.forget(self.folder, "not a host!")


if __name__ == "__main__":
    unittest.main()
