"""Bit 58: old hello must not hide pairing code from empty extension."""
import datetime as dt
import unittest
from pathlib import Path

from ja import extension_place as ep

ROOT = Path(__file__).resolve().parents[1]
CHOSEN = {"directory": "Profile 2", "name": "You"}


def value(**kw):
    base = {"installed": True, "installed_in_chosen": True,
            "chosen_profile": CHOSEN, "paired": True,
            "paired_ever": True, "paired_fresh": True,
            "permission_state": None, "folder_ready": True,
            "needs_profile_choice": False, "developer_mode": True}
    base.update(kw)
    return base


class PairingCodeTruth(unittest.TestCase):
    def test_old_hello_is_history_not_ready(self):
        r = ep.readiness(value(paired_fresh=False))
        self.assertFalse(r["ready"])
        self.assertTrue(r["paired_ever"])
        self.assertEqual(r["state"], "needs-pair")
        self.assertTrue(r["forward"])
        guide = ep.guide_state(value(paired_fresh=False))
        self.assertEqual(guide["current"], "pair")

    def test_fresh_hello_current_build_only(self):
        now = dt.datetime(2026, 12, 18, tzinfo=dt.timezone.utc)
        fresh = {"at": "2026-12-18T00:00:00Z", "build": "bit58-1"}
        old = {"at": "2026-12-01T00:00:00Z", "build": "bit58-1"}
        wrong = {"at": "2026-12-18T00:00:00Z", "build": "bit57-1"}
        self.assertTrue(ep._paired_fresh(fresh, "bit58-1", now))
        self.assertFalse(ep._paired_fresh(old, "bit58-1", now))
        self.assertFalse(ep._paired_fresh(wrong, "bit58-1", now))
        self.assertFalse(ep._paired_fresh({}, "bit58-1", now))

    def test_code_always_visible_and_copy_verified(self):
        ui = (ROOT / "web/src/components/ExtensionInstall.tsx").read_text("utf-8")
        self.assertIn("action: codeBox", ui)
        self.assertNotIn("action: paired ? undefined", ui)
        self.assertIn("navigator.clipboard.readText()", ui)
        self.assertIn("Code copied and checked", ui)
        self.assertIn("could not prove the copy", ui)
        self.assertIn("extension box is empty", ui)
        # Done screen also carries codeBox (storage cleared after Done).
        self.assertGreaterEqual(ui.count("{codeBox}"), 1)
        self.assertIn('data-pairing-code', ui)

    def test_no_silent_clipboard_overwrite(self):
        src = (ROOT / "src/ja/extension_place.py").read_text("utf-8")
        # Only explicit copy_folder_path may copy the folder path.
        self.assertEqual(src.count("helper.copy_to_clipboard"), 1)
        self.assertIn("never overwrite a copied pairing code", src)

    def test_extension_empty_state_words(self):
        options = (ROOT / "extension/options.js").read_text("utf-8")
        core = (ROOT / "extension/core.js").read_text("utf-8")
        self.assertIn("No code saved in this extension yet", options)
        self.assertIn("even if that step says Done", options)
        self.assertIn("even if that step says Done", core)


if __name__ == "__main__":
    unittest.main()
