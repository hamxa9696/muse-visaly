"""Bit 16: semantic concept scorer + active learning, measured.

The concept scorer is measured on HELD_OUT_2 (written before it was
implemented): coverage must rise with zero wrong fills and zero trap
fills.  Active learning: a parked wording the worker was unsure about
becomes a candidate-confirmed structure lesson when the candidate answers
it inline -- hash only, sensitive kinds never, undoable, never exported.
"""

import tempfile
import unittest
from pathlib import Path

from ja import inline, structure, understand
from ja.db import transaction
from paraphrase_cases import HELD_OUT_2


class ConceptBenchTests(unittest.TestCase):
    def test_held_out_2_coverage_and_no_wrong_fills(self):
        positives = [c for c in HELD_OUT_2 if c[1]]
        correct = wrong = 0
        for label, expected, kind in positives:
            got = understand.classify(label, {"type": kind})[0]
            if got == expected:
                correct += 1
            elif got:
                wrong += 1
        traps = [label for label, expected, kind in HELD_OUT_2
                 if not expected and understand.classify(label, {"type": kind})[0]]
        self.assertEqual(0, wrong)
        self.assertEqual([], traps)
        # before Bit 16 this bench scored 13/35 classify-only; the concept
        # scorer must keep most of that gain (29/34 when written)
        self.assertGreaterEqual(correct, 28)

    def test_optional_external_scorer_absent_is_normal_and_failure_safe(self):
        understand.register_scorer(None)
        self.assertEqual("email", understand.classify(
            "Email address", {"type": "text"})[0])

        def boom(label, texts):
            raise RuntimeError("optional extra broke")

        understand.register_scorer(boom)
        try:
            self.assertEqual("email", understand.classify(
                "Email address", {"type": "text"})[0])
        finally:
            understand.register_scorer(None)


class ActiveLearningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        with transaction(self.folder, create=True):
            pass

    def test_proposal_only_for_safe_unambiguous_parked_wordings(self):
        proposal = understand.propose(
            "How long have you been in professional work?", {"type": "text"})
        self.assertEqual("total_years", proposal["category"])
        # traps, sensitive and already-known wordings propose nothing
        self.assertIsNone(understand.propose(
            "Partner's email address", {"type": "text"}))
        self.assertIsNone(understand.propose(
            "Consent to pre-employment screening?", {"type": "radio"}))
        self.assertIsNone(understand.propose("Email address", {"type": "text"}))
        self.assertIsNone(understand.propose(
            "What is your favourite colour?", {"type": "text"}))

    def test_candidate_answer_teaches_wording_and_undo_removes_it(self):
        label = "How long have you been in professional work?"
        result = inline.answer(self.folder, "app1", {label: "6 years"})
        self.assertEqual("total_years", result["saved"][0]["learned"])
        self.assertEqual("total_years", structure.question_category(
            self.folder, label))
        # structure only: the answer itself is not in the learning record
        with transaction(self.folder) as connection:
            rows = [dict(r) for r in connection.execute(
                "SELECT * FROM structure_learning").fetchall()]
        self.assertEqual(1, len(rows))
        self.assertEqual("candidate", rows[0]["provenance"])
        self.assertNotIn("6 years", str(rows))
        # candidate-confirmed lessons never leave in a pack
        structure.set_sharing(self.folder, True)
        self.assertEqual([], structure.export_pack(self.folder)["entries"])
        # undo
        self.assertEqual(1, structure.forget_question(
            self.folder, label)["forgotten"])
        self.assertIsNone(structure.question_category(self.folder, label))

    def test_sensitive_parked_answer_teaches_nothing(self):
        result = inline.answer(
            self.folder, "app1",
            {"Consent to pre-employment screening?": "Yes"})
        self.assertIsNone(result["saved"][0]["learned"])
        with transaction(self.folder) as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM structure_learning").fetchone()[0]
        self.assertEqual(0, count)


if __name__ == "__main__":
    unittest.main()
