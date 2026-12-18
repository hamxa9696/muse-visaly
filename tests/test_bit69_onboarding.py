"""Bit 69: Option C revised onboarding — one screen of compact rows.

Done steps fold to one line with proof, the current step expands,
future steps stay quiet; the Chrome row carries the seven clicks in
order beside one still picture with both controls ringed and
labelled by step. Readiness/pairing/code/Allow logic is unchanged.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class OneScreenOnboarding(unittest.TestCase):
    def test_setup_is_one_screen_of_rows(self):
        ui = (ROOT / "web/src/pages/Setup.tsx").read_text("utf-8")
        for needle in ("OneScreenSetup", "SetupRowDetail",
                       "everything on one screen. Done steps fold away.",
                       "aria-expanded", "step.proof[0]",
                       "Stuck on a step? Tap it",
                       "Or jump to: Add Visaly to Chrome",
                       # Chrome done still routes to Documents, and
                       # name/email stay inline on that screen.
                       'section: "documents"',
                       "Add your CV and documents",
                       "First, your name and email"):
            self.assertIn(needle, ui)
        # No separate welcome map / dedicated step screens any more.
        for gone in ("SetupWelcome", "DedicatedSetupScreen",
                     "one step on each screen", "brand-gradient"):
            self.assertNotIn(gone, ui)

    def test_chrome_steps_in_order_with_still_picture(self):
        ui = (ROOT / "web/src/components/ExtensionInstall.tsx").read_text("utf-8")
        order = ["Open Manage extensions",
                 "three-dot ⋮ menu (top right) → Extensions → Manage extensions",
                 "Copy chrome://extensions",
                 "Turn ON “Developer mode”",
                 "Top right corner",
                 "Click “Load unpacked”",
                 "Top left. A window opens.",
                 "Click Downloads on the left. Pick Visaly-extension",
                 "Copy the code from the Visaly app. Paste it in the extension.",
                 "puzzle-piece icon (top right of Chrome) → pin",
                 "Click “Allow Visaly on employer sites”",
                 "Then click Allow.",
                 "Visaly ticks this itself",
                 "Waiting… Visaly is watching Chrome"]
        at = [ui.index(words) for words in order]
        self.assertEqual(at, sorted(at))
        # One still picture, both rings, labelled by step.
        for needle in ("ChromeExtensionsPicture",
                       "Step 2 · top right", "Step 3 · top left",
                       "Appears here after step 4",
                       "The picture never changes by itself",
                       'data-guide="one-screen"'):
            self.assertIn(needle, ui)
        self.assertEqual(ui.count("data-picture="), 1)

    def test_build_is_current(self):
        for rel in ("extension/build.json", "extension/build.py",
                    "extension/options.js", "extension/popup.js",
                    "extension/service-worker.js",
                    "src/ja/web/handoff.py"):
            self.assertIn("bit75-1", (ROOT / rel).read_text("utf-8"), rel)
        self.assertIn('"version": "0.75.1"',
                      (ROOT / "extension/manifest.json").read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
