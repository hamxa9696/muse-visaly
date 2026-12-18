"""Onboarding-confusion fix: setup states come from system-run proof,
never a manual tick; the extension card exists before a profile does."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja import setupchecks

ROOT = Path(__file__).resolve().parents[1]


def checks(**over):
    base = {
        "checked_at": "2026-12-17T12:00:00+00:00", "system": "mac",
        "os": "Darwin 24", "python": "3.12.1", "python_ready": True,
        "chrome": {"found": True, "answered": True, "version": "Chrome 140"},
        "writers": {
            "claude": {"label": "Claude Code", "found": True, "answered": True,
                       "version": "2.0 (Claude Code)", "signed_in": True, "linked": True},
            "codex": {"label": "Codex", "found": False, "answered": False,
                      "version": "", "signed_in": False, "linked": False},
        },
        "local_writer": {"state": "needs_app"}, "writer_linked": True,
        "app_answering": True,
        "extension": {"installed": True, "profiles": ["Default"], "paired": True,
                      "seen": {"at": "2026-12-17T11:59:00Z",
                               "permission": {"state": "granted", "https": True,
                                              "tabs": True, "can_auto_fill": True}}},
        "form_database": {"shipped_version": 1, "shipped_entries": 103,
                          "installed_version": 1, "opted_out": False},
        "profile": {"started": True, "done": True,
                    "steps": {"documents": True, "answers": True, "profile": True,
                              "knowledge": True, "sending": True}},
    }
    base.update(over)
    return base


class SetupChecks(unittest.TestCase):
    def test_all_proof_means_ready_with_proof_lines(self):
        view = setupchecks.derive(checks())
        self.assertTrue(view["ready"])
        self.assertEqual(view["done_count"], view["total"])
        writer = next(s for s in view["steps"] if s["key"] == "writer")
        self.assertIn("signed in and ready", " ".join(writer["proof"]))
        ext = next(s for s in view["steps"] if s["key"] == "extension")
        self.assertIn("Visaly can work on employer sites", " ".join(ext["proof"]))

    def test_first_screen_truth_before_profile_or_extension(self):
        view = setupchecks.derive(checks(
            writer_linked=False,
            writers={
                "claude": {"label": "Claude Code", "found": True, "answered": True,
                           "version": "2.0", "signed_in": None, "linked": False},
                "codex": {"label": "Codex", "found": False, "answered": False,
                          "version": "", "signed_in": False, "linked": False}},
            extension={"installed": False, "profiles": [], "paired": False, "seen": {}},
            profile={"started": False, "done": False, "steps": {}},
            form_database={"shipped_version": 1, "shipped_entries": 103,
                           "installed_version": None, "opted_out": False}))
        states = {s["key"]: s["state"] for s in view["steps"]}
        self.assertEqual(states["computer"], "done")   # system proved it
        self.assertEqual(states["install"], "done")    # app is answering
        self.assertEqual(states["writer"], "needs_you")
        self.assertEqual(states["extension"], "needs_you")
        self.assertEqual(states["about-you"], "needs_you")
        self.assertEqual(states["check"], "waiting")
        self.assertFalse(view["ready"])
        for step in view["steps"]:
            self.assertTrue(step["proof"], step["key"])
            self.assertIn(step["status_label"], ("Done", "Needs you", "Waiting"))

    def test_probe_version_timeout_and_redaction(self):
        def boom(*a, **k):
            raise TimeoutError
        self.assertEqual(setupchecks.probe_version(["x"], runner=boom), (False, ""))
        class Done:
            returncode = 0
            stdout = "claude 2.0 token=secretvalue\n"
            stderr = ""
        ok, line = setupchecks.probe_version(["x"], runner=lambda *a, **k: Done())
        self.assertTrue(ok)
        self.assertNotIn("secretvalue", line)

    def test_extension_status_and_place_before_profile(self):
        from ja import extension_place
        with mock.patch.object(extension_place, "_helper") as helper:
            helper.return_value.installed_in_chrome.return_value = []
            helper.return_value.find_chrome.return_value = "/chrome"
            status = extension_place.status(None)  # must not raise pre-profile
            self.assertFalse(status["installed"])
            helper.return_value.stage.return_value = Path("/tmp/Visaly-extension")
            helper.return_value.copy_to_clipboard.return_value = True
            placed = extension_place.place(None)
            # Pairing code is available before a profile exists; the old
            # "write your name and email, click again" loop is gone.
            self.assertTrue(placed["pairing"]["code"])
            words = " ".join(placed["steps"])
            self.assertIn("Developer mode", words)
            self.assertIn("The Visaly app shows you a code here on this screen. The code is in the box below. Click “Copy the code”. Go to the extension page. Chrome opened it for you. Paste the code in the box there. Click “Check and save code”.", words)
            self.assertNotIn("name and email", words)

    def test_paired_hello_records_proof_without_code(self):
        from ja.web import handoff, state
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with mock.patch.object(state, "folder", return_value=folder), \
                    mock.patch.object(handoff, "known", return_value=True):
                self.assertTrue(handoff.hello(
                    "extension", "code", "bit35-1",
                    permission={"state": "granted", "https": True,
                                "tabs": True, "canAutoFill": True}))
                seen = handoff.extension_seen(folder)
            self.assertEqual(seen["permission"]["state"], "granted")
            self.assertNotIn("code", json.dumps(seen))

    def test_overview_ui_contract_and_motion(self):
        ui = (ROOT / "web/src/pages/Setup.tsx").read_text("utf-8")
        for needle in ["OneScreenSetup", "SetupRowDetail", "SetupSummary", "DetailsScreen",
                       "/setup/checks", "Proof it is done", "aria-current",
                       "← Back", "Next step", "Auto-advance",
                       "Needs you", "Check again", "motion/react",
                       "useReducedMotion", "everything on one screen", "ExtensionInstall"]:
            self.assertIn(needle, ui)
        self.assertNotIn("This step is done", ui)  # no manual tick confusion
        ext = (ROOT / "web/src/components/ExtensionInstall.tsx").read_text("utf-8")
        self.assertIn("checking Chrome", ext)
        self.assertNotIn("if (!data) return null", ext)
        deps = json.loads((ROOT / "web/package.json").read_text("utf-8"))["dependencies"]
        self.assertIn("motion", deps)  # already-developed library, no new dep


if __name__ == "__main__":
    unittest.main()
