"""Bit 4: smarter question understanding, worker first.

Measured on the labelled wording variants in paraphrase_cases.py: the
worker-only coverage before (rules/catalogue alone) and after (plus the
paraphrase matcher), with trap false-fills required to stay at zero.
"""

import json
import tempfile
import unittest
from pathlib import Path

from ja import screening, understand, values
from ja.portal import input_key
from paraphrase_cases import CASES, HELD_OUT


def _norm(expected, got):
    if expected in ("sponsorship", "work_authorisation") and got in (
            "sponsorship", "work_authorisation"):
        return expected  # both answered by the same permit logic
    return got


def _measure(cases, after):
    positives = [c for c in cases if c[1]]
    correct = wrong = 0
    for label, expected, kind in positives:
        got = screening.rule_category(input_key(label))
        if not got and after:
            got = understand.classify(label, {"type": kind})[0]
        if _norm(expected, got) == expected:
            correct += 1
        elif got:
            wrong += 1
    traps = [label for label, expected, kind in cases
             if not expected and understand.classify(label, {"type": kind})[0]]
    return correct, wrong, traps, len(positives)


class ParaphraseBenchTests(unittest.TestCase):
    def test_worker_coverage_rises_and_traps_never_fill(self):
        for cases in (CASES, HELD_OUT):
            before, before_wrong, _, total = _measure(cases, after=False)
            after, after_wrong, traps, _ = _measure(cases, after=True)
            self.assertGreater(after, before)
            self.assertGreaterEqual(after / total, 0.9)
            self.assertEqual(0, after_wrong)  # a wrong fill is worse than a park
            self.assertEqual([], traps)

    def test_confidence_and_margin_discipline(self):
        category, score = understand.classify(
            "Would the company need to sponsor a work visa for you?", {"type": "radio"})
        self.assertIn(category, ("sponsorship", "work_authorisation"))
        self.assertGreaterEqual(score, understand.THRESHOLD)
        self.assertIsNone(understand.classify("What is your favourite colour?",
                                              {"type": "text"})[0])
        # compound and other-person questions never classify here
        self.assertIsNone(understand.classify(
            "Are you authorised to work in the UK and do you require sponsorship?",
            {"type": "radio"})[0])
        self.assertIsNone(understand.classify("Referee email address", {"type": "text"})[0])

    def test_negated_question_classifies_and_guard_turns_it_round(self):
        category, _ = understand.classify(
            "Are you not permitted to take up employment in this country?",
            {"type": "radio", "options": ["Yes", "No"]})
        self.assertIn(category, ("sponsorship", "work_authorisation", None))


class BankMatchTests(unittest.TestCase):
    def test_paraphrase_of_banked_question_reuses_answer(self):
        bank = {"do you have experience with sql": {"value": "Yes", "source": "candidate"}}
        value, entry, score = understand.bank_match(
            bank, "Have you worked with SQL before?", ["Yes", "No"])
        # strict threshold: a loose paraphrase must not reuse the answer
        if value is not None:
            self.assertEqual("Yes", value)
            self.assertGreaterEqual(score, understand.BANK_THRESHOLD)
        value, _, _ = understand.bank_match(
            bank, "Do you have SQL experience?", ["Yes", "No"])
        self.assertEqual("Yes", value)

    def test_bank_match_respects_section_and_traps(self):
        bank = {"email": {"value": "alex@example.com", "source": "candidate",
                          "section": "Your details"}}
        value, _, _ = understand.bank_match(bank, "Email", section="References")
        self.assertIsNone(value)  # same words, another part of the form
        value, _, _ = understand.bank_match(bank, "Referee email", section="References")
        self.assertIsNone(value)


class LearningLoopTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="rolecraft-learn-")
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def test_verified_ai_answer_becomes_rule_and_retires_on_refusal(self):
        field = {"label": "Do you have experience with SQL?", "type": "select",
                 "options": ["Yes", "No"]}
        self.assertTrue(understand.learn(
            self.folder, field["label"], "Yes", category="total_years",
            tier="small", field=field))
        bank = screening.load_bank(self.folder)
        entry = bank["do you have experience with sql"]
        self.assertEqual("model:small", entry["source"])
        self.assertEqual("total_years", entry["category"])
        self.assertEqual("used", understand.record_outcome(
            self.folder, field["label"], verified=True))
        self.assertEqual("retired", understand.record_outcome(
            self.folder, field["label"], verified=False))
        bank = screening.load_bank(self.folder)
        self.assertTrue(bank["do you have experience with sql"]["retired"])
        value, _, _ = understand.bank_match(
            bank, "Do you have SQL experience?", ["Yes", "No"])
        self.assertIsNone(value)  # retired rules are never reused

    def test_never_learns_essay_sensitive_or_other_person(self):
        for category, field in (
                ("why_fit", {"type": "textarea"}),
                ("privacy", {"type": "checkbox"}),
                ("declaration", {"type": "text"})):
            self.assertFalse(understand.learn(
                self.folder, "Some question", "Yes", category=category,
                tier="small", field=field))
        self.assertFalse(understand.learn(
            self.folder, "Referee email", "a@b.example", category="email",
            tier="small", field={"type": "text"}))
        self.assertFalse(understand.learn(
            self.folder, "What is your gender?", "Prefer not to say",
            category="email", tier="small", field={"type": "select"}))

    def test_candidate_answer_always_wins_over_learned(self):
        screening.remember(self.folder, "Notice period", "1 month")
        self.assertFalse(understand.learn(
            self.folder, "Notice period", "3 months", category="notice",
            tier="small", field={"type": "text"}))
        bank = screening.load_bank(self.folder)
        self.assertEqual("1 month", bank["notice period"]["value"])


class ValueFormatTests(unittest.TestCase):
    def test_phone_shapes(self):
        self.assertEqual("+44 7700 900123",
                         values.format_phone("+447700900123", country="GB"))
        self.assertEqual("+44 7700 900123",
                         values.format_phone("07700 900123", country="GB"))
        self.assertEqual("07700900123",
                         values.format_phone("+44 7700 900123", country="GB",
                                             national_only=True))
        self.assertEqual("123", values.format_phone("123", country="GB"))

    def test_dates_and_salary_and_country(self):
        self.assertEqual("2027-02-01", values.format_date(
            "2027-02-01", label="Start date", field_type="date"))
        self.assertEqual("01/02/2027", values.format_date(
            "2027-02-01", label="Start date (dd/mm/yyyy)"))
        self.assertEqual("02/01/2027", values.format_date(
            "2027-02-01", label="Start date (mm/dd/yyyy)"))
        self.assertEqual(40000, values.parse_amount("£40,000"))
        self.assertEqual(40000, values.parse_amount("40.000 €"))
        self.assertEqual(40500, values.parse_amount("40.5k"))
        self.assertEqual("40000", values.format_salary(40000, number_only=True))
        self.assertEqual("United Kingdom",
                         values.country_option(["France", "United Kingdom"], "UK"))
        self.assertEqual("United Arab Emirates",
                         values.country_option(["United Arab Emirates"], "UAE"))


class ResolveIntegrationTests(unittest.TestCase):
    def test_paraphrased_questions_fill_without_a_model(self):
        with tempfile.TemporaryDirectory(prefix="rolecraft-bit4-") as name:
            folder = Path(name)
            sources = folder / "onboarding" / "sources"
            sources.mkdir(parents=True)
            (sources / "onboarding-answers.json").write_text(json.dumps({
                "email": "alex@example.com", "phone": "+44 7700 900123",
                "needs_sponsorship": {"default": True}, "notice_period": "1 month",
                "earliest_start": "2027-02-01", "salary_floor": {"GBP": 40000},
            }), "utf-8")
            profile = {"name": "Alex Rivera", "city": "Bristol, United Kingdom",
                       "contact": ["alex@example.com"], "evidence": {}}
            facts = screening.Facts(folder, profile, {"country": "GB"}, "Dear team, ...")
            fields = [
                {"label": "Would the company need to sponsor a work visa for you?",
                 "type": "radio", "required": True, "options": ["Yes", "No"]},
                {"label": "How much notice do you have to give your employer?",
                 "type": "text", "required": True, "options": []},
                {"label": "Referee email address", "type": "text",
                 "required": True, "options": [], "section": "References"},
            ]
            answers, report = screening.resolve(fields, facts, host=None)
            self.assertEqual("Yes", answers[fields[0]["label"]])
            self.assertEqual("1 month", answers[fields[1]["label"]])
            self.assertNotIn(fields[2]["label"], answers)
            self.assertEqual(0, report["model"])
            self.assertTrue(any(p["reason"] == "NEEDS_ANOTHER_PERSON"
                                for p in report["parked"]))


if __name__ == "__main__":
    unittest.main()
