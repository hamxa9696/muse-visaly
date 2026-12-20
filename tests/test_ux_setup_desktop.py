"""UX/setup/desktop slice: partial/declined valid, pairing proof,
wrong profile, cache key, per-user Chrome, launch failure proof,
installer/cmd contracts, extension core continue labels."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja import desktop_launch, setupchecks
from tests.test_setupchecks import checks

ROOT = Path(__file__).resolve().parents[1]


def ext_step(view):
    return next(s for s in view["steps"] if s["key"] == "extension")


def with_permission(state):
    data = checks()
    data["extension"]["seen"]["permission"] = {"state": state}
    return data


class SetupReadyChoices(unittest.TestCase):
    def test_partial_and_declined_are_valid_choices(self):
        for state in ("partial-https", "partial-tabs", "declined",
                      "revoked"):
            view = setupchecks.derive(with_permission(state))
            self.assertEqual(ext_step(view)["state"], "done", state)
            self.assertTrue(view["ready"], state)

    def test_unknown_permission_is_not_done(self):
        view = setupchecks.derive(with_permission("unknown"))
        self.assertEqual(ext_step(view)["state"], "needs_you")

    def test_stale_pairing_hello_warns_not_traps(self):
        # Bit 58: old hello is history, not Done — extension may
        # have been reinstalled empty. Guide shows code again and
        # forward stays open; it never traps.
        data = checks()
        data["extension"]["seen"]["at"] = "2026-11-01T11:59:00Z"
        view = setupchecks.derive(data)
        self.assertEqual(ext_step(view)["state"], "needs_you")
        self.assertIn("hello", " ".join(ext_step(view)["proof"]))

    def test_build_mismatch_hello_warns_not_traps(self):
        data = checks()
        data["extension"].update(expected_build="bit52-1",
                                 seen_build="bit51-1",
                                 build_mismatch=True)
        data["extension"]["seen"]["build"] = "bit51-1"
        view = setupchecks.derive(data)
        self.assertEqual(ext_step(view)["state"], "needs_you")

    def test_wrong_profile_install_is_not_done(self):
        data = checks()
        data["extension"].update(
            installed=True, installed_in_chosen=False,
            chosen_profile={"directory": "Profile 1", "name": "Work"})
        view = setupchecks.derive(data)
        self.assertEqual(ext_step(view)["state"], "needs_you")
        self.assertIn("different Chrome profile",
                      " ".join(ext_step(view)["proof"]))

    def test_formdb_proof_and_headline_grammar(self):
        view = setupchecks.derive(checks())
        install = next(s for s in view["steps"] if s["key"] == "install")
        self.assertIn("form lessons", " ".join(install["proof"]))
        one = setupchecks.derive(with_permission("unknown"))
        self.assertIn("1 thing needs you", one["headline"])

    def test_cache_is_keyed_by_folder_and_profile(self):
        setupchecks._CACHE.update(at=0.0, value=None, key=None)
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(setupchecks, "_extension",
                                   return_value={}), \
                    mock.patch.object(setupchecks, "_form_database",
                                      return_value={}), \
                    mock.patch.object(setupchecks, "chrome_path",
                                      return_value=None):
                first = setupchecks.collect(folder=tmp, profile={"a": 1})
                again = setupchecks.collect(folder=tmp, profile={"a": 1})
                self.assertIs(first, again)
                other = setupchecks.collect(folder=tmp + "-other",
                                            profile={"a": 1})
                self.assertIsNot(first, other)

    def test_windows_per_user_chrome_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            chrome = (Path(tmp) / "Google" / "Chrome" /
                      "Application" / "chrome.exe")
            chrome.parent.mkdir(parents=True)
            chrome.write_text("", encoding="utf-8")
            empty = str(Path(tmp) / "empty")
            with mock.patch.dict(os.environ, {
                    "LOCALAPPDATA": tmp, "PROGRAMFILES": empty,
                    "PROGRAMFILES(X86)": empty}):
                self.assertEqual(setupchecks.chrome_path("windows"),
                                 str(chrome))


class DesktopLaunchFailure(unittest.TestCase):
    def test_no_browser_wording_does_not_say_pick_chrome(self):
        result = desktop_launch._fail_closed(
            "http://127.0.0.1:8765", reason="no-browser")
        self.assertIn("Install Google Chrome or Microsoft Edge",
                      result["error"])
        self.assertNotIn("pick your Chrome profile", result["error"])

    def test_spawn_proof_nonzero_exit_fails(self):
        class Proc:
            def poll(self):
                return 3
        self.assertEqual(desktop_launch._spawn_proof(Proc()),
                         "exit code 3")

        class Ok:
            def poll(self):
                return 0
        self.assertIsNone(desktop_launch._spawn_proof(Ok()))
        self.assertIsNone(desktop_launch._spawn_proof(None))


class InstallerContracts(unittest.TestCase):
    def read(self, name):
        return (ROOT / name).read_text("utf-8")

    def test_no_rolecraft_user_facing_in_installers(self):
        for name in ("install.sh", "install.ps1", "uninstall.sh",
                     "uninstall.ps1"):
            self.assertNotIn("Rolecraft is", self.read(name), name)
            self.assertNotIn("Rolecraft requires", self.read(name), name)
        self.assertIn("Visaly is installed", self.read("install.sh"))
        self.assertIn("Visaly is installed", self.read("install.ps1"))

    def test_uninstall_shortcut_and_schedule_order(self):
        ps1 = self.read("uninstall.ps1")
        self.assertIn("launch_desktop.pyw", ps1)
        self.assertLess(ps1.index("schtasks"), ps1.index("Remove-Item"))
        sh = self.read("uninstall.sh")
        self.assertIn("Visaly.app", sh)
        self.assertLess(sh.index("LaunchAgents"), sh.index("rm -rf"))

    def test_cmd_files(self):
        self.assertNotIn("timeout /t 15", self.read("Install Visaly.cmd"))
        place = self.read("Place Extension.cmd")
        self.assertEqual(place.count("place_extension.py"), 2)  # py/python branches
        self.assertIn("exit /b %code%", place)

    def test_bootstrap_pull_failure_stops(self):
        self.assertIn("nothing was installed", self.read("bootstrap.ps1"))

    def test_hidden_css_and_desk_open(self):
        self.assertIn("[hidden]", self.read("web/src/index.css"))
        self.assertIn("[hidden]", self.read("extension/extension.css"))
        self.assertIn("[hidden]", self.read("extension/panel.html"))
        desk = self.read("web/src/components/Desk.tsx")
        self.assertIn('a === "open" || a === "own"', desk)


@unittest.skipUnless(shutil.which("node"), "node not available")
class ExtensionCoreContinue(unittest.TestCase):
    def test_continue_label_matches_action_when_unpaired(self):
        script = """
const fs = require('fs');
eval(fs.readFileSync('extension/core.js', 'utf8'));
const core = globalThis.VisalyExtCore;
for (const state of ['partial-tabs', 'revoked', 'unknown', 'granted']) {
  const ux = core.permissionUx({state}, {paired: false, reachable: false});
  if (ux.continue.action === 'code' &&
      !ux.continue.label.includes('code step')) {
    console.error(state, ux.continue); process.exit(1);
  }
  if (ux.summary.detail.includes('Code saved')) {
    console.error('summary claims code saved', state); process.exit(1);
  }
}
console.log('ok');
"""
        done = subprocess.run(["node", "-e", script], cwd=ROOT,
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
