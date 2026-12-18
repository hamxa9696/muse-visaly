"""Bit 68: answer parked questions inline; real Chrome routing.

Work authorisation and friends are questions with Yes/No buttons, not
error lines. Declarations/signatures/assessments stay confirm-only.
Forms open in the candidate's real Chrome whenever the extension is
installed in the chosen profile and has paired once — a build
mismatch after an update never silently routes to Visaly's browser.
"""
import unittest

from ja import extension_place, trustcheck

PARKED = [
    {"label": "Are you legally authorized to work in the United Kingdom?",
     "reason_code": "sensitive", "required": True},
    {"label": "Will you now or in the future require sponsorship?",
     "required": True},
    {"label": "I confirm the information is accurate and complete",
     "reason_code": "declaration", "required": True},
    {"label": "Notice period", "required": True},
    {"label": "How did you hear about us?",
     "options": ["LinkedIn", "Referral"], "required": True},
    {"label": "Earliest start date", "type": "date", "required": True},
    {"label": "How many years of experience do you have?",
     "required": True},
    {"label": "Signature", "reason_code": "signature", "required": True},
]
DECL = [{"label": "I confirm the information is accurate and complete",
         "ticked": False}]


class NeedsYou(unittest.TestCase):
    def setUp(self):
        self.check = trustcheck.build(
            answers={"Full name": "Alex"}, parked=PARKED, declarations=DECL)
        self.by_label = {i["label"]: i for i in self.check["needs_you"]}

    def test_work_authorisation_is_yesno_not_an_error(self):
        item = self.by_label[
            "Are you legally authorized to work in the United Kingdom?"]
        self.assertEqual(item["kind"], "yesno")
        self.assertEqual(item["options"], ["Yes", "No"])
        self.assertTrue(item["answerable"])
        self.assertTrue(item["sensitive"])

    def test_kinds(self):
        kinds = {label: i["kind"] for label, i in self.by_label.items()}
        self.assertEqual(kinds["Notice period"], "text")
        self.assertEqual(kinds["How did you hear about us?"], "choice")
        self.assertEqual(kinds["Earliest start date"], "date")
        self.assertEqual(
            kinds["How many years of experience do you have?"], "number")

    def test_declaration_and_signature_confirm_only_once(self):
        # named in declarations: one line there, no duplicate card here
        self.assertNotIn(
            "I confirm the information is accurate and complete",
            self.by_label)
        bare = trustcheck.needs_you_items(PARKED)
        decl = {i["label"]: i for i in bare}[
            "I confirm the information is accurate and complete"]
        self.assertEqual(decl["kind"], "confirm-only")
        self.assertFalse(decl["answerable"])
        self.assertFalse(self.by_label["Signature"]["answerable"])
        # the declaration is not also a "still needs you" error line
        self.assertFalse(any(
            b.startswith("I confirm") and "still needs you" in b
            for b in self.check["blockers"]))

    def test_duplicate_parked_labels_show_once(self):
        check = trustcheck.build(parked=PARKED + PARKED, declarations=DECL)
        labels = [i["label"] for i in check["needs_you"]]
        self.assertEqual(len(labels), len(set(labels)))


def _value(**over):
    base = {"chosen_profile": {"name": "Work", "directory": "Profile 1"},
            "installed": True, "installed_in_chosen": True,
            "installed_disabled": False, "paired": True,
            "paired_ever": True, "paired_fresh": True,
            "permission_state": "granted", "build_mismatch": False,
            "paired_build": "bit68-1", "expected_build": "bit68-1"}
    return {**base, **over}


class RouteDecision(unittest.TestCase):
    def test_real_chrome_when_installed_and_paired(self):
        route = extension_place.route_decision(value=_value())
        self.assertEqual(route["home"], "extension")
        self.assertIn("your Chrome", route["reason"])

    def test_build_mismatch_after_update_still_real_chrome(self):
        # the live bug: hello from the previous build made readiness
        # fail and the form silently opened in Visaly's browser
        route = extension_place.route_decision(value=_value(
            paired_fresh=False, build_mismatch=True,
            paired_build="bit67-1", permission_state=None))
        self.assertEqual(route["home"], "extension")
        self.assertIn("Reload the extension", route["reason"])

    def test_fallbacks_name_the_reason(self):
        cases = [
            (_value(installed_in_chosen=False), "not installed"),
            (_value(paired_ever=False, paired=False), "not paired"),
            (_value(chosen_profile=None), "no Chrome profile"),
            (_value(installed_disabled=True), "switched off"),
        ]
        for value, words in cases:
            route = extension_place.route_decision(value=value)
            self.assertEqual(route["home"], "window", words)
            self.assertIn(words, route["reason"])
            self.assertTrue(route["diagnostic"])


if __name__ == "__main__":
    unittest.main()
