"""Bit 56: one readiness state machine, no stuck guide, explicit
Open Chrome clicks always open (2s double-click dedupe only)."""
import unittest
from pathlib import Path

from ja import extension_place as ep
from ja import setupchecks

ROOT = Path(__file__).resolve().parents[1]
CHOSEN = {"directory": "Default", "name": "You"}


def value(**kw):
    base = {"installed": True, "installed_in_chosen": True,
            "chosen_profile": CHOSEN, "paired": True,
            "permission_state": "granted", "repair_needed": False,
            "build_mismatch": False, "installed_disabled": False}
    base.update(kw)
    return base


class ReadinessMatrix(unittest.TestCase):
    def test_ready_despite_stale_folder_warning(self):
        r = ep.readiness(value(repair_needed=True, build_mismatch=True))
        self.assertTrue(r["ready"])
        self.assertTrue(r["warning"])
        self.assertTrue(r["forward"])

    def test_every_state_has_next_action(self):
        cases = [
            value(installed=False, installed_in_chosen=False),
            value(installed_in_chosen=False),
            value(paired=False),
            value(permission_state=None),
            value(permission_state="unknown"),
            value(permission_state="not-asked"),
            value(installed_disabled=True),
            value(permission_state="declined"),
            value(permission_state="partial-https"),
            value(),
        ]
        for v in cases:
            r = ep.readiness(v)
            self.assertTrue(r["next_action"], r)
            if r["installed_here"] and not r["disabled"]:
                self.assertTrue(r["forward"], r)

    def test_needs_permission_forward_but_not_ready(self):
        r = ep.readiness(value(permission_state=None))
        self.assertEqual(r["state"], "needs-permission")
        self.assertFalse(r["ready"])
        self.assertTrue(r["forward"])

    def test_guide_complete_matches_readiness(self):
        v = value(repair_needed=True, folder_ready=True,
                  needs_profile_choice=False, developer_mode=True)
        self.assertTrue(ep.guide_state(v)["complete"])

    def test_setupchecks_agree_with_readiness(self):
        ext = value(repair_needed=True, folder_ready=True,
                    seen={"at": "2020-01-01T00:00:00Z",
                          "build": "bit40-1",
                          "permission": {"state": "granted"}},
                    readiness=ep.readiness(value(repair_needed=True)))
        checks = {
            "writers": {}, "writer_linked": True,
            "local_writer": {"state": "ready"}, "extension": ext,
            "profile": {"started": True, "done": True, "steps": {}},
            "form_database": {"installed_version": 1},
            "python_ready": True, "chrome": {"found": True},
            "checked_at": "2026-12-18T00:00:00Z", "system": "mac",
        }
        steps = {s["key"]: s for s in setupchecks.derive(checks)["steps"]}
        self.assertEqual(steps["extension"]["state"], "done")

    def test_explicit_open_dedupe_is_two_seconds(self):
        self.assertEqual(ep.EXPLICIT_OPEN_DEDUPE_SECONDS, 2)
        src = (ROOT / "src/ja/extension_place.py").read_text("utf-8")
        self.assertIn("cooldown=EXPLICIT_OPEN_DEDUPE_SECONDS", src)

    def test_frontend_forward_actions(self):
        ui = (ROOT / "web/src/components/ExtensionInstall.tsx").read_text("utf-8")
        for needle in ("Open Chrome to Allow", "Open Chrome<",
                       "Back to Done", "data.readiness",
                       '["profile", "open", "pair", "allow"]',
                       "setFinished(false); setShowGuide(true)"):
            self.assertIn(needle, ui)
        setup = (ROOT / "web/src/pages/Setup.tsx").read_text("utf-8")
        self.assertIn("Add your CV and documents", setup)

    def test_grant_hellos(self):
        sw = (ROOT / "extension/service-worker.js").read_text("utf-8")
        grant = sw.split("chrome.permissions.onAdded")[1].split(
            "chrome.permissions.onRemoved")[0]
        self.assertIn("hello()", grant)


if __name__ == "__main__":
    unittest.main()
