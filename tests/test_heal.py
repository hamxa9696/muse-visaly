"""Bit 23: self-healing selectors with rollback.

Redesign variants measured: wrapper added, label reworded, neighbours moved,
duplicate labels, sensitive boxes. A false heal is worse than a park.
"""

import tempfile
import unittest
from pathlib import Path

from ja import formlearn, heal

EXPECTED = {"label": "Highest education level", "role": "combobox", "type": "",
            "kind": "choice", "section": "Education",
            "neighbours": ["University", "Graduation year"], "kit_hint": "select"}


def candidate(label, **over):
    base = {**EXPECTED, "label": label}
    base.update(over)
    return base


CASES = [
    # wrapper added, classes renamed: same words, same neighbourhood
    {"expected": EXPECTED, "answer_index": 1,
     "candidates": [candidate("University name", role="textbox", kind="text"),
                    candidate("Highest education level", kit_hint="picker")]},
    # label reworded by the redesign
    {"expected": EXPECTED, "answer_index": 0,
     "candidates": [candidate("Highest level of education"),
                    candidate("Current job title", role="textbox", kind="text")]},
    # neighbours moved/reordered, section renamed
    {"expected": EXPECTED, "answer_index": 0,
     "candidates": [candidate("Highest education level", section="Background",
                              neighbours=["Graduation year", "University"])]},
    # duplicate labels: ambiguous, must park
    {"expected": EXPECTED, "answer_index": None,
     "candidates": [candidate("Highest education level"),
                    candidate("Highest education level")]},
    # a different question entirely: must park, never false-heal
    {"expected": EXPECTED, "answer_index": None,
     "candidates": [candidate("Notice period", neighbours=["Start date"])]},
    # role changed: a text box is not the dropdown, however alike
    {"expected": EXPECTED, "answer_index": None,
     "candidates": [candidate("Highest education level", role="textbox", kind="text")]},
    # sensitive boxes never heal
    {"expected": {**EXPECTED, "label": "Bank account number"},
     "answer_index": None,
     "candidates": [candidate("Bank account number")]},
    {"expected": {**EXPECTED, "label": "I declare this is true"},
     "answer_index": None,
     "candidates": [candidate("I declare this is true")]},
    {"expected": {**EXPECTED, "label": "Signature"},
     "answer_index": None, "candidates": [candidate("Signature")]},
    # gone entirely
    {"expected": EXPECTED, "answer_index": None, "candidates": []},
]


class HealDecision(unittest.TestCase):
    def test_redesign_benchmark_repairs_without_false_heals(self):
        result = heal.benchmark(CASES)
        self.assertEqual(result["false_heals"], 0)
        self.assertEqual(result["repaired"], result["healable"])
        self.assertEqual(result["repair_rate"], 1.0)
        self.assertEqual(result["parked_right"], 7)

    def test_ambiguous_and_sensitive_park_with_plain_words(self):
        dup = heal.decide(EXPECTED, [candidate("Highest education level")] * 2)
        self.assertFalse(dup["healed"])
        self.assertEqual(dup["reason"], "ambiguous")
        self.assertIn("fill it in yourself", dup["words"])
        bank = heal.decide({**EXPECTED, "label": "Payment card number"},
                           [candidate("Payment card number")])
        self.assertEqual(bank["reason"], "sensitive")

    def test_remap_steps_follows_moved_nodes_and_refuses_ambiguity(self):
        steps = [{"do": "click", "index": 1},
                 {"do": "select_option", "index": 2, "option": "ANSWER"}]
        old = [{"tag": "div", "role": "", "type": "", "text": "", "cls": ["wrap-1"]},
               {"tag": "button", "role": "combobox", "type": "button", "text": "Choose",
                "cls": ["select-9"]},
               {"tag": "input", "role": "", "type": "text", "text": "", "cls": [],
                "target": True}]
        # redesign: wrapper added at the front, class tails changed
        new = [{"tag": "div", "role": "", "type": "", "text": "", "cls": ["shell"]},
               {"tag": "div", "role": "", "type": "", "text": "", "cls": ["wrap-2"]},
               {"tag": "button", "role": "combobox", "type": "button", "text": "Choose",
                "cls": ["select-42"]},
               {"tag": "input", "role": "", "type": "text", "text": "", "cls": [],
                "target": True}]
        remapped = heal.remap_steps(steps, old, new)
        self.assertEqual([s["index"] for s in remapped], [2, 3])
        twin = new + [{"tag": "button", "role": "combobox", "type": "button",
                       "text": "Choose", "cls": ["select-7"]}]
        self.assertIsNone(heal.remap_steps(steps, old, twin))

    def test_verified_needs_read_back(self):
        self.assertTrue(heal.verified("Bachelor's", "Bachelor's"))
        self.assertFalse(heal.verified("Bachelor's", "Master's"))
        self.assertTrue(heal.verified("Yes", "", state_changed=True))
        self.assertFalse(heal.verified("Yes", ""))


class HealRecipes(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.old_kit, self.new_kit = "0123456789abcdef", "fedcba9876543210"
        self.steps = [{"do": "click", "index": 1},
                      {"do": "select_option", "index": 2, "option": "ANSWER"}]
        formlearn.recipe_result(self.folder, self.old_kit, True, steps=self.steps,
                                host="jobs.example.com", kind="choice",
                                identity=EXPECTED, nodes=[{"tag": "div"}])

    def test_identity_and_version_ride_in_payload(self):
        payload = formlearn.usable_recipes(self.folder)[self.old_kit]
        self.assertEqual(payload["version"], 1)
        self.assertEqual(payload["identity"]["label"], "Highest education level")

    def test_verified_heal_writes_new_version_and_supersedes_old(self):
        healed_steps = [{"do": "click", "index": 2},
                        {"do": "select_option", "index": 3, "option": "ANSWER"}]
        entry = formlearn.heal_recipe(self.folder, self.old_kit, self.new_kit,
                                      healed_steps, identity=EXPECTED,
                                      host="jobs.example.com", kind="choice")
        self.assertEqual(entry["version"], 2)
        self.assertEqual(entry["provenance"], "healed")
        self.assertEqual(entry["history"][-1]["steps"], self.steps)
        usable = formlearn.usable_recipes(self.folder)
        self.assertIn(self.new_kit, usable)
        self.assertNotIn(self.old_kit, usable)
        self.assertTrue(formlearn.recipes(self.folder)[self.old_kit]["quarantined"])

    def test_healed_version_failing_before_proving_itself_rolls_back(self):
        healed_steps = [{"do": "click", "index": 2}]
        formlearn.heal_recipe(self.folder, self.old_kit, self.new_kit, healed_steps,
                              identity=EXPECTED)
        entry = formlearn.recipe_result(self.folder, self.new_kit, False)
        self.assertTrue(entry["rolled_back"])
        self.assertTrue(entry["quarantined"])
        self.assertEqual(entry["steps"], self.steps)
        self.assertNotIn(self.new_kit, formlearn.usable_recipes(self.folder))

    def test_manual_rollback_restores_previous_quarantined(self):
        formlearn.heal_recipe(self.folder, self.old_kit, self.new_kit,
                              [{"do": "click", "index": 2}], identity=EXPECTED)
        entry = formlearn.rollback_recipe(self.folder, self.new_kit)
        self.assertEqual(entry["steps"], self.steps)
        self.assertTrue(entry["quarantined"])

    def test_never_heal_sensitive_or_bad_steps(self):
        self.assertIsNone(formlearn.heal_recipe(
            self.folder, self.old_kit, self.new_kit, [{"do": "click", "index": 1}],
            identity={**EXPECTED, "label": "Signature"}))
        self.assertIsNone(formlearn.heal_recipe(
            self.folder, self.old_kit, self.new_kit,
            [{"do": "type", "index": 1, "text": "words of its own"}],
            identity=EXPECTED))
        self.assertIsNone(formlearn.heal_recipe(
            self.folder, "not-a-kit", self.new_kit, [{"do": "click", "index": 1}],
            identity=EXPECTED))


if __name__ == "__main__":
    unittest.main()
