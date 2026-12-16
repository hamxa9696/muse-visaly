"""Bit 15: adjacent steps — scheduling, references, onboarding, assessments."""

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from ja import adjacent, screening


class ClassifyTests(unittest.TestCase):
    def test_kinds_and_assessment_wins(self):
        self.assertEqual("assessment", adjacent.classify(
            "Onboarding pack: complete your coding challenge"))
        self.assertEqual("scheduling", adjacent.classify(
            "Choose your interview slot"))
        self.assertEqual("reference", adjacent.classify(
            "Professional references: referee details"))
        self.assertEqual("onboarding", adjacent.classify(
            "New starter onboarding and payroll details"))
        self.assertEqual("offer", adjacent.classify(
            "Accept the offer and sign the contract"))
        self.assertEqual("application", adjacent.classify(
            "Why do you want this role?"))

    def test_ordinary_essay_is_not_an_assessment(self):
        self.assertEqual("", adjacent.park_reason(
            {"label": "Why this role?", "type": "textarea"}))
        self.assertIn("assessment", adjacent.park_reason(
            {"label": "Write a function that reverses a list",
             "type": "textarea"}))


class SchedulingTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        adjacent.set_preferences(self.folder, {
            "timezone": "Asia/Karachi",
            "windows": [{"days": ["Mon", "Tue", "Wed", "Thu", "Fri"],
                         "start": "09:00", "end": "17:00"}],
            "blackout_dates": ["2027-01-05"],
            "min_notice_hours": 12,
        })

    def test_proposals_convert_zones_and_never_book(self):
        # Mon 2027-01-04 09:00 London = 14:00 Karachi: inside the window.
        out = adjacent.propose_slots(self.folder, [
            {"id": "a", "start": "2027-01-04T09:00:00", "timezone": "Europe/London"},
            {"id": "b", "start": "2027-01-04T13:00:00", "timezone": "Europe/London"},
            {"id": "c", "start": "2027-01-05T09:00:00", "timezone": "Europe/London"},
            {"id": "d", "start": "2027-01-06T09:00:00", "timezone": "Europe/London",
             "taken": True},
            {"id": "e", "start": "2027-01-06T09:00:00"},
        ], now=datetime(2027, 1, 1, tzinfo=timezone.utc))
        self.assertFalse(out["booked"])
        self.assertEqual(["a"], [p["id"] for p in out["proposals"]])
        self.assertIn("14:00 PKT", out["proposals"][0]["your_time"])
        self.assertIn("09:00 GMT", out["proposals"][0]["employer_time"])
        self.assertFalse(out["proposals"][0]["calendar_checked"])
        whys = {r["id"]: r["why"] for r in out["refused"]}
        self.assertIn("outside", whys["b"])
        self.assertIn("unavailable", whys["c"])
        self.assertIn("taken", whys["d"])
        self.assertIn("no time zone", whys["e"])

    def test_dst_shift_is_explicit(self):
        # After the March clock change London is BST: 09:00 BST = 13:00 PKT.
        out = adjacent.propose_slots(self.folder, [
            {"id": "dst", "start": "2027-04-05T09:00:00",
             "timezone": "Europe/London"}],
            now=datetime(2027, 4, 1, tzinfo=timezone.utc))
        self.assertIn("13:00 PKT", out["proposals"][0]["your_time"])
        self.assertIn("BST", out["proposals"][0]["employer_time"])

    def test_min_notice_and_confirm_gate(self):
        out = adjacent.propose_slots(self.folder, [
            {"id": "soon", "start": "2027-01-04T09:00:00",
             "timezone": "Europe/London"}],
            now=datetime(2027, 1, 4, 0, 0, tzinfo=timezone.utc))
        self.assertEqual([], out["proposals"])
        slot = {"id": "a", "start": "2027-01-04T09:00:00",
                "timezone": "Europe/London"}
        refused = adjacent.confirm_slot(self.folder, slot)
        self.assertFalse(refused["recorded"])
        done = adjacent.confirm_slot(self.folder, slot, candidate_confirmed=True)
        self.assertTrue(done["recorded"])
        self.assertFalse(done["booked"])  # employer's button stays theirs
        stored = json.loads((self.folder / adjacent.STORE).read_text("utf-8"))
        self.assertEqual("a", stored["confirmed"][0]["id"])

    def test_bad_preferences_refused_plainly(self):
        with self.assertRaises(ValueError):
            adjacent.set_preferences(self.folder, {"timezone": "Nowhere/Place"})
        with self.assertRaises(ValueError):
            adjacent.set_preferences(self.folder, {
                "windows": [{"days": ["Mon"], "start": "17:00", "end": "09:00"}]})


class ReferenceTests(unittest.TestCase):
    CANDIDATE = {"name": "Alex Rivera", "email": "alex@example.com"}

    def test_never_invented_never_self_never_without_consent(self):
        self.assertFalse(adjacent.prepare_reference(
            self.CANDIDATE, {}, consent_confirmed=True)["ready"])
        self.assertIn("someone else", adjacent.prepare_reference(
            self.CANDIDATE, {"name": "Alex Rivera", "email": "a@b.co"},
            consent_confirmed=True)["why"])
        self.assertIn("someone else", adjacent.prepare_reference(
            self.CANDIDATE, {"name": "A. Rivera", "email": "alex@example.com"},
            consent_confirmed=True)["why"])
        parked = adjacent.prepare_reference(
            self.CANDIDATE, {"name": "Sam Lee", "email": "sam@example.com"})
        self.assertEqual("referee-consent", parked["needs"])
        self.assertFalse(parked["sent"])

    def test_draft_only_with_candidate_words(self):
        out = adjacent.prepare_reference(
            self.CANDIDATE, {"name": "Sam Lee", "email": "sam@example.com"},
            company="Northwind", role="Manager", words="My exact words.",
            consent_confirmed=True)
        self.assertTrue(out["ready"])
        self.assertFalse(out["sent"])
        self.assertEqual("My exact words.", out["draft"])


class OnboardingTests(unittest.TestCase):
    def test_plan_parks_sensitive_and_uploads(self):
        plan = adjacent.onboarding_plan([
            {"label": "Full name", "type": "text"},
            {"label": "Bank account number", "type": "text"},
            {"label": "National insurance number", "type": "text"},
            {"label": "Right to work declaration", "type": "checkbox"},
            {"label": "Proof of identity", "type": "file"},
            {"label": "Signature", "type": "text"},
        ])
        self.assertEqual(["Full name"], [p["label"] for p in plan["prepare"]])
        self.assertEqual(5, len(plan["parked"]))

    def test_bank_details_never_banked(self):
        for label in ("Bank account number", "Sort code", "IBAN",
                      "Tax code", "Passport number",
                      "May we contact your referee"):
            allowed, _ = screening.bankable(label)
            self.assertFalse(allowed, label)
        folder = Path(tempfile.mkdtemp())
        out = screening.remember(folder, "Bank account number", "12345678")
        self.assertFalse(out["saved"])
        self.assertFalse((folder / screening.BANK_FILE).exists())


class ResolveGateTests(unittest.TestCase):
    """The gate sits inside screening.resolve: parked before bank/AI."""

    def facts(self):
        folder = Path(tempfile.mkdtemp())
        return screening.Facts(folder, {"contact": ["alex@example.com"]}, {})

    def test_assessment_and_bank_park_without_ai(self):
        calls = []
        fields = [
            {"label": "Coding challenge answer", "type": "textarea",
             "required": True},
            {"label": "Bank account number", "type": "text", "required": True},
            {"label": "Choose interview time", "type": "radio",
             "section": "Schedule your interview", "required": True,
             "options": ["Mon 09:00", "Tue 14:00"]},
        ]
        answers, report = screening.resolve(
            fields, self.facts(),
            invoker=lambda *a, **k: calls.append(a) or {})
        self.assertEqual({}, answers)
        self.assertEqual([], calls)
        self.assertEqual(3, len(report["parked"]))
        self.assertTrue(all(p["reason"] == "ADJACENT_STEP"
                            for p in report["parked"]))

    def test_right_to_work_application_question_still_answered_by_rules(self):
        # The onboarding park must not swallow ordinary application
        # work-authorisation questions.
        self.assertEqual("", adjacent.park_reason(
            {"label": "Are you authorised to work in the UK?",
             "type": "radio", "section": "Eligibility"}))


if __name__ == "__main__":
    unittest.main()
