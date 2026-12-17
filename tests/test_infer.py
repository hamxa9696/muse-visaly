import tempfile
import unittest
from datetime import date
from pathlib import Path

from ja import infer, screening, trustcheck

EXAMPLE = {"citizenships": ["PK"], "residence_country": "PK",
           "no_permits_elsewhere": True, "gender": "Man", "religion": "Muslim",
           "target_countries": ["GB", "AE"],
           "driving_licences": {"PK": True, "GB": False}}


class InferTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())

    def test_user_example_inferences_and_questions(self):
        result = infer.record_facts(self.folder, EXAMPLE)
        by_key = {i["key"]: i for i in result["inferences"]}
        self.assertEqual(by_key["nationality"]["value"], "Pakistani")
        self.assertTrue(by_key["work_authorisation.PK"]["value"])
        self.assertFalse(by_key["needs_sponsorship.PK"]["value"])
        self.assertTrue(by_key["needs_sponsorship.default"]["value"])
        self.assertFalse(by_key["work_authorisation.default"]["value"])
        self.assertIn("no visa or work permit", by_key["needs_sponsorship.default"]["reasoning"])
        self.assertTrue(by_key["driving_licence.PK"]["value"])
        self.assertFalse(by_key["driving_licence.GB"]["value"])
        asked = {q["key"] for q in result["questions"]}
        self.assertIn("driving_licence.AE", asked)       # per country, not carried
        self.assertIn("veteran", asked)
        self.assertIn("disability", asked)
        self.assertNotIn("ethnicity", by_key)            # never inferred
        # sensitive/legal/diversity need confirmation before first use
        self.assertEqual(infer.usable(self.folder).keys(),
                         {"driving_licence.PK", "driving_licence.GB"})
        infer.confirm(self.folder, ["nationality", "gender", "religion",
                                    "needs_sponsorship.default",
                                    "work_authorisation.default"])
        usable = infer.usable(self.folder)
        self.assertEqual(usable["gender"]["value"], "Man")
        self.assertEqual(usable["religion"]["value"], "Muslim")
        self.assertTrue(infer.needs_sponsorship(self.folder, "GB"))
        self.assertFalse(infer.needs_sponsorship(self.folder, "PK"))

    def test_screening_uses_confirmed_inference_marked_inferred(self):
        infer.record_facts(self.folder, EXAMPLE)
        infer.confirm(self.folder, ["nationality", "gender", "religion",
                                    "needs_sponsorship.default",
                                    "work_authorisation.default",
                                    "needs_sponsorship.PK", "work_authorisation.PK"])
        facts = screening.Facts(self.folder, {"name": "Test Person"},
                                {"country": "GB"})
        fields = [
            {"label": "What is your nationality?", "type": "text", "required": True},
            {"label": "Will you require visa sponsorship?", "type": "radio",
             "options": ["Yes", "No"], "required": True},
            {"label": "Gender", "type": "radio", "options": ["Man", "Woman"],
             "required": False},
            {"label": "Do you hold a full driving licence for this country?",
             "type": "radio", "options": ["Yes", "No"], "required": True},
        ]
        answers, report = screening.resolve(fields, facts)
        self.assertEqual(answers["What is your nationality?"], "Pakistani")
        self.assertEqual(answers["Will you require visa sponsorship?"], "Yes")
        self.assertEqual(answers["Gender"], "Man")
        self.assertEqual(answers["Do you hold a full driving licence for this country?"], "No")
        self.assertEqual(report["sources"]["Gender"], "inferred")
        check = trustcheck.build(answers=answers, sources=report["sources"])
        prov = {i["label"]: i["provenance"] for i in check["items"]}
        self.assertEqual(prov["Gender"], "inferred")

    def test_unconfirmed_sensitive_parks_or_prefer_not(self):
        infer.record_facts(self.folder, EXAMPLE)
        facts = screening.Facts(self.folder, {"name": "Test"}, {"country": "GB"})
        value = screening.sensitive_answer(
            "gender", {"label": "Gender", "options": ["Man", "Prefer not to say"]}, facts)
        self.assertEqual(value, "Prefer not to say")

    def test_contradiction_and_correction_cascade(self):
        infer.record_facts(self.folder, EXAMPLE)
        infer.confirm(self.folder, ["nationality", "needs_sponsorship.default"])
        # correction: now also a GB citizen -> sponsorship default reasoning changes,
        # old confirmation is retracted, GB matrix appears
        result = infer.record_facts(self.folder, {"citizenships": ["PK", "GB"]})
        by_key = {i["key"]: i for i in result["inferences"]}
        self.assertIn("work_authorisation.GB", by_key)
        self.assertTrue(by_key["needs_sponsorship.default"]["needs_confirmation"])
        bad = infer.infer({"citizenships": ["PK"], "residence_country": "GB",
                           "no_permits_elsewhere": True})
        self.assertTrue(bad["contradictions"])
        self.assertIn("contradiction", {q["key"] for q in bad["questions"]})

    def test_permit_expiry_asked_and_expired(self):
        facts = {"citizenships": ["PK"], "residence_country": "AE",
                 "permits": [{"country": "AE", "kind": "residence visa"}]}
        result = infer.infer(facts, today=date(2026, 12, 17))
        self.assertIn("permit_expiry.AE", {q["key"] for q in result["questions"]})
        expired = infer.infer(
            {**facts, "permits": [{"country": "AE", "kind": "work permit",
                                   "expiry": "2025-01-01"}]},
            today=date(2026, 12, 17))
        row = expired["work_matrix"]["AE"]
        self.assertFalse(row["authorised"])
        self.assertTrue(row["expired"])

    def test_override_wins_and_no_name_inference(self):
        infer.record_facts(self.folder, EXAMPLE)
        infer.confirm(self.folder, ["nationality"])
        infer.override(self.folder, "nationality", "Pakistani (dual)")
        self.assertEqual(infer.usable(self.folder)["nationality"]["value"],
                         "Pakistani (dual)")
        empty = infer.infer({})
        self.assertEqual(empty["inferences"], [])
        self.assertTrue(empty["questions"])


if __name__ == "__main__":
    unittest.main()
