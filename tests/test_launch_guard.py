"""Bit 46: browser/PowerShell must never open again and again.

Root causes pinned here: setup checks executed `chrome --version`
on a poll (Windows opens a browser for that), console children had
no hidden-window flags, Chrome could launch with no profile named
(sign-up window), and no cooldown stopped repeat opens.
"""
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class DownloadsFolder(unittest.TestCase):
    def _place(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "place_dl", ROOT / "scripts" / "place_extension.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_downloads_first_desktop_then_home(self):
        place = self._place()
        home = Path("/home/t")
        got = place.staged_destination(
            "mac", home=home, environ={}, writable=lambda p: True)
        self.assertEqual(got, home / "Downloads" / "Visaly-extension")
        got = place.staged_destination(
            "mac", home=home, environ={},
            writable=lambda p: p.name == "Desktop")
        self.assertEqual(got, home / "Desktop" / "Visaly-extension")
        got = place.staged_destination(
            "mac", home=home, environ={}, writable=lambda p: False)
        self.assertEqual(got, home / "Visaly-extension")

    def test_windows_onedrive_downloads_from_registry(self):
        place = self._place()
        reg = lambda guid, env: Path(r"C:\Users\t\OneDrive\Downloads")
        got = place.staged_destination(
            "windows", home=Path(r"C:\Users\t"),
            environ={"USERPROFILE": r"C:\Users\t"}, registry=reg,
            writable=lambda p: True)
        self.assertEqual(got.name, "Visaly-extension")
        self.assertIn("OneDrive", str(got))

    def test_old_home_folder_does_not_count_ready(self):
        place = self._place()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "Downloads").mkdir()
            old = place.stage(home / "Visaly-extension", build=False)
            self.assertTrue(place.folder_ready(old))
            with mock.patch.dict("os.environ", {}, clear=False):
                import os
                os.environ.pop("VISALY_EXTENSION_DIR", None)
                dest = place.staged_destination(
                    "other", home=home, environ={})
            self.assertEqual(dest, home / "Downloads" / "Visaly-extension")
            self.assertFalse(place.folder_ready(dest))


class SingleFlight(unittest.TestCase):
    def test_double_click_and_polling_storm_open_once(self):
        from ja import extension_place as ep
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            results = [ep.claim_browser_open(folder, "test", "k",
                                             now=1000 + i * 0.1)
                       for i in range(20)]
            self.assertEqual([r[0] for r in results].count(True), 1)
            session = json.loads(
                (folder / "chrome-extension-install-session.json")
                .read_text("utf-8"))
            self.assertEqual(len(session["suppressed"]), 19)
            self.assertIn("Repeat opens Visaly stopped: 19",
                          ep.diagnostics(folder, profiles=[],
                                         chosen=None,
                                         helper=mock.Mock(
                                             chrome_profiles=lambda: [],
                                             find_chrome=lambda: None,
                                             system_name=lambda: "windows",
                                             chrome_picker_info=lambda: {})))

    def test_concurrent_claims_open_once(self):
        from ja import extension_place as ep
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            out = []
            threads = [threading.Thread(
                target=lambda: out.append(
                    ep.claim_browser_open(folder, "t", "k2")[0]))
                for _ in range(10)]
            [t.start() for t in threads]
            [t.join() for t in threads]
            self.assertEqual(out.count(True), 1)

    def test_invalid_or_missing_profile_opens_nothing(self):
        from ja import extension_place as ep
        for profiles in ([], [{"directory": "Default", "name": "P"},
                              {"directory": "Profile 1", "name": "W"}]):
            helper = mock.Mock()
            helper.chrome_profiles.return_value = profiles
            helper.validate_profile.side_effect = \
                ep._helper().validate_profile
            helper.find_chrome.return_value = "/chrome"
            helper.system_name.return_value = "windows"
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(ep, "_helper", return_value=helper):
                result = ep.open_manage_extensions(
                    Path(tmp), opener=lambda c: None, explicit=True)
            self.assertFalse(result["opened"])
            helper.open_extensions_page.assert_not_called()

    def test_dashboard_fail_closed_and_single_open(self):
        from ja import desktop_launch, extension_place as ep
        helper = mock.Mock()
        helper.chrome_profiles.return_value = []
        helper.find_chrome.return_value = "/chrome"
        opened = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ep, "_record_root",
                                  return_value=Path(tmp)):
            result = desktop_launch.open_dashboard(
                opener=opened.append, helper=helper)
            self.assertFalse(result["opened"])
            self.assertEqual(opened, [])
            helper.chrome_profiles.return_value = [
                {"directory": "Profile 2", "name": "Muhammad"}]
            helper.launch_command.side_effect = \
                lambda c, d, u: [c, f"--profile-directory={d}", u]
            helper.system_name.return_value = "windows"
            with mock.patch.object(ep, "choose_profile",
                                   return_value={"directory": "Profile 2",
                                                 "name": "Muhammad"}):
                first = desktop_launch.open_dashboard(
                    opener=opened.append, helper=helper)
                second = desktop_launch.open_dashboard(
                    opener=opened.append, helper=helper)
            self.assertTrue(first["opened"])
            self.assertTrue(second["already_open"])
            self.assertEqual(len(opened), 1)


class HiddenWindows(unittest.TestCase):
    def test_quiet_flags_both_mechanisms(self):
        from ja import desktop
        with mock.patch.object(desktop, "windows", return_value=True):
            flags = desktop.quiet_flags()
        self.assertEqual(flags["creationflags"], 0x08000000)
        self.assertEqual(flags["startupinfo"].wShowWindow, 0)
        self.assertTrue(flags["startupinfo"].dwFlags & 1)
        args = desktop.powershell_args("powershell.exe", "x")
        self.assertIn("Hidden", args)

    def test_setup_checks_never_execute_chrome(self):
        from ja import setupchecks
        calls = []

        def runner(command, **kwargs):
            calls.append(command)
            return mock.Mock(returncode=0, stdout="1.0", stderr="")

        with mock.patch.object(setupchecks, "chrome_path",
                               return_value=r"C:\chrome.exe"), \
                mock.patch.object(setupchecks, "_writer_probes",
                                  return_value={}), \
                mock.patch.object(setupchecks, "_extension",
                                  return_value={}), \
                mock.patch.object(setupchecks, "_form_database",
                                  return_value={}):
            setupchecks._CACHE.update(at=0, value=None)
            value = setupchecks.collect(runner=runner, force=True)
        self.assertTrue(value["chrome"]["found"])
        self.assertFalse(any("chrome" in str(c[0]).lower()
                             for c in calls if c))

    def test_no_bare_powershell_or_chrome_probe_in_code(self):
        for rel in ("src/ja/web/handoff.py", "src/ja/desktop.py",
                    "src/ja/setupchecks.py"):
            text = (ROOT / rel).read_text("utf-8")
            self.assertNotIn('"-NoProfile", "-NonInteractive", "-Command"',
                             text, rel)
        fix = (ROOT / "Fix and Start Visaly.cmd").read_text("utf-8")
        self.assertIn("VisalyFixAndStart", fix)  # mutex: one run
        # The user double-clicked it: its progress window must be visible.
        self.assertNotIn("-WindowStyle Hidden", fix)


if __name__ == "__main__":
    unittest.main()
