"""One-double-click Windows repair+start script contract.

The person double-clicks "Fix and Start Visaly.cmd" and relays
nothing to anyone: it updates, runs the extension checks, retires
the hand-made launcher by renaming (never deleting), points the
desktop shortcut at the official launcher, starts Visaly once, and
saves a plain report. These tests pin that contract and the safety
rules (no deletions, no killing processes, no profile changes).
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "Fix and Start Visaly.cmd"


class FixAndStart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = SCRIPT.read_text("utf-8")

    def test_one_double_click_file_at_repo_root(self):
        self.assertTrue(SCRIPT.is_file())
        # batch header hands over to the embedded PowerShell, so the
        # single file works from the repo folder or the Desktop
        self.assertIn("powershell.exe", self.text)
        self.assertIn("VISALY_FIX_DIR", self.text)
        self.assertIn("ExecutionPolicy Bypass", self.text)

    def test_steps_in_order_plain_words(self):
        markers = [
            "Step 1 of 6: Updating Visaly",
            "Step 2 of 6: Running the extension checks",
            "Step 3 of 6: Tidying the old start files",
            "Step 4 of 6: Making the desktop Visaly button work",
            "Step 5 of 6: Starting Visaly",
            "Step 6 of 6: Writing the help report",
            "Done - now follow Step 1 on screen.",
        ]
        # the Done line lives in the Finish helper defined up top,
        # so only the six step lines are order-checked
        positions = [self.text.index(marker) for marker in markers[:-1]]
        self.assertEqual(positions, sorted(positions))
        self.assertIn(markers[-1], self.text)

    def test_update_failure_changes_nothing_else(self):
        self.assertIn("git pull --ff-only", self.text)
        self.assertIn("Nothing else was changed", self.text)

    def test_runs_the_extension_checks_and_says_all_good_or_wrong(self):
        self.assertIn("tests.test_place_extension", self.text)
        self.assertIn("PYTHONUTF8", self.text)
        self.assertIn("PASS: checks all good", self.text)
        self.assertIn("Checks: something is wrong", self.text)

    def test_retires_by_renaming_never_deleting(self):
        self.assertIn("launch_desktop.pyw", self.text)
        self.assertIn("visaly.ico", self.text)
        self.assertIn("Rename-Item", self.text)
        self.assertIn(".old", self.text)
        # tracked files (the official launcher) are never touched
        self.assertIn("git ls-files", self.text)
        self.assertIn("part of Visaly, left alone", self.text)

    def test_official_launcher_and_shortcut(self):
        self.assertIn(r"scripts\launch_desktop.pyw", self.text)
        self.assertIn("Visaly.lnk", self.text)
        self.assertIn("WScript.Shell", self.text)

    def test_starts_once_and_waits_for_the_port(self):
        # proof via the official launcher's exit code, not a hidden
        # Start-Process claim; the port honours VISALY_PORT
        self.assertEqual(self.text.count("Start-Process"), 0)
        self.assertIn("-m ja.desktop_launch", self.text)
        self.assertIn("VISALY_PORT", self.text)
        self.assertNotIn("29 checks", self.text)
        self.assertNotIn("Documents\\ChatGPT", self.text)
        self.assertIn("A step above failed, so Visaly was not started",
                      self.text)

    def test_report_saved_with_diagnostics(self):
        self.assertIn("Visaly-fix-log.txt", self.text)
        self.assertIn("extension_place", self.text)
        self.assertIn("Visaly is in Chrome:", self.text)
        self.assertIn("Code worked:", self.text)

    def test_nothing_destructive(self):
        lowered = self.text.lower()
        for forbidden in ("remove-item", "del ", "erase", "rmdir",
                          "stop-process", "taskkill", "kill ",
                          "profile-directory=", "--user-data-dir"):
            self.assertNotIn(forbidden, lowered,
                             f"script must never contain {forbidden!r}")

    def test_clear_exit_codes(self):
        self.assertIn("Finish $root 2", self.text)   # could not start
        self.assertIn("Finish $root 1", self.text)   # a step failed
        self.assertIn("Finish $root 0", self.text)   # done


if __name__ == "__main__":
    unittest.main()
