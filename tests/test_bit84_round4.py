"""Bit 84 (Verifier round 3 -> round 4): held-out commitment landed,
flaky token test fixed, sentinels on every L4 screen, ratchet to
zero for web handlers, except-pass recorded not swallowed,
hash-pinned lock, Gate R real-machine plan.

The commitment/flaky/sentinel-coverage assertions live in
test_bit83_sentinels_gate_r.py and test_filler.py (the gates the
Verifier named); this file covers the new behaviour.
"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location(
    "visaly_sentinels", ROOT / "scripts" / "sentinels.py")
sentinels = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sentinels)


class RecordedFailureTests(unittest.TestCase):
    def test_quiet_check_failure_is_recorded_in_update_state(self):
        from ja import selfupdate
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(
                    selfupdate, "check",
                    side_effect=RuntimeError("boom")):
                selfupdate._quiet_check(None, tmp, None)
            state = selfupdate.load_state(tmp)
            self.assertEqual("check-failed", state["state"])
            self.assertIn("could not check for updates just now",
                          state["message"])
            self.assertIn("Nothing was changed", state["message"])

    def test_launch_update_failure_is_recorded_not_silent(self):
        from ja import selfupdate
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(
                    selfupdate, "mode", return_value="notify"), \
                    mock.patch.object(
                        selfupdate, "check",
                        side_effect=RuntimeError("offline")):
                result = selfupdate.maybe_update_on_launch(folder=tmp)
            self.assertIsNone(result)  # opening never blocks
            state = selfupdate.load_state(tmp)
            self.assertEqual("check-failed", state["state"])
            self.assertIn("on open", state["message"])


class RatchetTests(unittest.TestCase):
    def test_web_handler_ratchet_is_zero(self):
        baseline = json.loads(
            (ROOT / "quality/banned-baseline.json").read_text("utf-8"))
        self.assertEqual({}, baseline["counts"]["raw-async-onclick"])
        self.assertEqual({}, baseline["counts"]["onclick-api-call"])
        total = sum(baseline["counts"]["except-pass"].values())
        self.assertLessEqual(total, 119)  # bit85 widened detector (was 73 comment-blind); see EXCEPT-PASS-AUDIT.md


class HashLockTests(unittest.TestCase):
    def test_every_pin_carries_hashes_and_ci_requires_them(self):
        spec = importlib.util.spec_from_file_location(
            "verify_pins", ROOT / "scripts" / "verify_pins.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        problems, _notes, counts = module.verify(
            root=ROOT, require_hashes=True)
        self.assertEqual([], problems)
        self.assertEqual(counts["python_pins"],
                         counts["python_hashed"])
        self.assertGreaterEqual(counts["python_pins"], 30)
        ci = (ROOT / ".github/workflows/checks.yml").read_text("utf-8")
        self.assertIn("pip install --require-hashes "
                      "-r requirements.lock", ci)


class SentinelHookTests(unittest.TestCase):
    def test_check_page_filters_classes_but_runs_all(self):
        snapshot = {
            "name": "fixture", "text": "undefined here",
            "controls": [{"label": "", "tag": "button",
                          "visible": True,
                          "rect": {"width": 10, "height": 10}}],
            "timers": [], "messages": [], "console_errors": [],
            "network_errors": [], "layout": {}, "lists": [],
            "perf": {}}
        page = mock.Mock()
        page.evaluate.return_value = dict(snapshot)
        all_findings = sentinels.check_page(page, "fixture", [])
        self.assertEqual({"raw-text", "dead-button"},
                         {f["sentinel"] for f in all_findings})
        page.evaluate.return_value = dict(snapshot)
        narrowed = sentinels.check_page(
            page, "fixture", [],
            classes=("raw-text", "console-network"))
        self.assertEqual(["raw-text"],
                         [f["sentinel"] for f in narrowed])


class GateRPlanTests(unittest.TestCase):
    def test_real_machine_plan_names_unproven(self):
        plan = (ROOT / "quality/GATE-R-REAL-MACHINE.md") \
            .read_text("utf-8")
        for phrase in ("Owner Mac", "Owner Windows",
                       "Non-owner human tester", "UNPROVEN",
                       "never submitted"):
            self.assertIn(phrase, plan)


if __name__ == "__main__":
    unittest.main()
