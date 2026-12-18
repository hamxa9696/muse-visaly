"""Bit 55: synced-but-stuck, profile picker, Chrome opening.

Live report: pairing synced but the flow did not move on and did
not take details; Visaly stopped asking which Chrome profile; and
Chrome would not open. Root causes pinned here: a partial Chrome
info_cache hid real profiles (picker suppressed, wrong profile
opened), the extension Done card had no Continue, a remembered
profile could never be changed, the Windows dashboard needed a
profile to reach the in-dashboard picker, and a failed/slow
restage burned the open claim so retry was refused.
"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _place():
    spec = importlib.util.spec_from_file_location(
        "visaly_place_extension_bit55",
        ROOT / "scripts" / "place_extension.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


place = _place()


def _chrome_root(tmp, cache, folders):
    root = Path(tmp) / "Chrome"
    for directory, prefs in folders.items():
        folder = root / directory
        folder.mkdir(parents=True)
        (folder / "Preferences").write_text(json.dumps(prefs), "utf-8")
    (root / "Local State").write_text(json.dumps(
        {"profile": {"info_cache": cache}}), "utf-8")
    return root


class ProfileEnumeration(unittest.TestCase):
    def test_partial_info_cache_does_not_hide_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _chrome_root(
                tmp,
                {"Default": {"name": "Personal"}},
                {"Default": {},
                 "Profile 1": {"profile": {"name": "Jobs"}},
                 "Profile 2": {}})
            profiles = place.chrome_profiles(roots=[root])
            self.assertEqual(
                [(p["directory"], p["name"]) for p in profiles],
                [("Default", "Personal"), ("Profile 1", "Jobs"),
                 ("Profile 2", "Profile 2")])

    def test_guest_and_system_profiles_not_offered(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _chrome_root(
                tmp,
                {"Default": {"name": "Personal"},
                 "Guest Profile": {"name": "Guest"},
                 "System Profile": {"name": "System"}},
                {"Default": {}, "Guest Profile": {},
                 "System Profile": {}})
            profiles = place.chrome_profiles(roots=[root])
            self.assertEqual([p["directory"] for p in profiles],
                             ["Default"])

    def test_windows_roots_without_localappdata(self):
        roots = place.chrome_profile_roots(
            system="windows", home=Path("C:/Users/Alex"),
            environ={"USERPROFILE": "C:/Users/Alex"})
        self.assertEqual(
            roots,
            [Path("C:/Users/Alex/AppData/Local/Google/Chrome/User Data")])
        from ja import desktop_app
        edge = desktop_app.edge_profile_roots(
            system="win32", home=Path("C:/Users/Alex"), environ={})
        self.assertEqual(
            edge,
            [Path("C:/Users/Alex/AppData/Local/Microsoft/Edge/User Data")])


class OpenReliability(unittest.TestCase):
    def _helper(self, **over):
        helper = mock.Mock()
        helper.chrome_profiles.return_value = [
            {"directory": "Default", "name": "Personal"},
            {"directory": "Profile 1", "name": "Jobs"}]
        helper.validate_profile.side_effect = place.validate_profile
        helper.find_chrome.return_value = "/chrome"
        helper.system_name.return_value = "windows"
        helper.folder_ready.return_value = True
        helper.launch_command.side_effect = (
            lambda c, d, u: [c, f"--profile-directory={d}", u])
        for key, value in over.items():
            setattr(helper, key, value)
        return helper

    def _open(self, tmp, helper, opener):
        from ja import extension_place as ep
        folder = Path(tmp)
        ep.remember_profile(folder, {"directory": "Profile 1",
                                     "name": "Jobs"})
        with mock.patch.object(ep, "_helper", return_value=helper):
            return ep.open_manage_extensions(
                folder, opener=opener, explicit=True)

    def test_failed_spawn_releases_claim_and_retry_opens(self):
        class Dead:
            def poll(self):
                return 1
        helper = self._helper()
        helper.open_extensions_page.side_effect = (
            lambda c, d, runner=None, url=None: runner(
                [c, f"--profile-directory={d}", url]))
        with tempfile.TemporaryDirectory() as tmp:
            first = self._open(tmp, helper, lambda cmd: Dead())
            self.assertFalse(first["opened"])
            self.assertIn("did not open", first["error"])
            second = self._open(tmp, helper, lambda cmd: None)
            self.assertTrue(second["opened"], second)

    def test_stage_failure_is_plain_error_not_crash(self):
        helper = self._helper()
        helper.folder_ready.return_value = False
        helper.stage.side_effect = SystemExit("could not make folder")
        with tempfile.TemporaryDirectory() as tmp:
            result = self._open(tmp, helper, lambda cmd: None)
            self.assertFalse(result["opened"])
            self.assertIn("Get the folder ready", result["error"])
            helper.open_extensions_page.assert_not_called()

    def test_ready_folder_is_not_restaged_on_open(self):
        helper = self._helper()
        helper.open_extensions_page.return_value = None
        with tempfile.TemporaryDirectory() as tmp:
            result = self._open(tmp, helper, lambda cmd: None)
            self.assertTrue(result["opened"], result)
            helper.stage.assert_not_called()


class LauncherPicker(unittest.TestCase):
    def test_multi_profile_asks_then_opens_chosen(self):
        from ja import desktop_launch, extension_place as ep
        helper = mock.Mock()
        helper.chrome_profiles.return_value = [
            {"directory": "Default", "name": "Personal"},
            {"directory": "Profile 1", "name": "Jobs"}]
        helper.validate_profile.side_effect = place.validate_profile
        helper.find_chrome.return_value = "/chrome"
        helper.system_name.return_value = "windows"
        opened = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ep, "_record_root",
                                  return_value=Path(tmp)):
            result = desktop_launch.open_dashboard(
                opener=opened.append, helper=helper, platform="win32",
                chooser=lambda profiles, platform: profiles[1])
            self.assertTrue(result["opened"], result)
            self.assertEqual(result["profile"]["directory"], "Profile 1")
            self.assertIn("--profile-directory=Profile 1",
                          opened[0])
            remembered = ep.remembered_profile(
                None, helper.chrome_profiles.return_value)
            self.assertEqual(remembered["directory"], "Profile 1")

    def test_picker_cancelled_opens_nothing(self):
        from ja import desktop_launch, extension_place as ep
        helper = mock.Mock()
        helper.chrome_profiles.return_value = [
            {"directory": "Default", "name": "Personal"},
            {"directory": "Profile 1", "name": "Jobs"}]
        helper.validate_profile.side_effect = place.validate_profile
        helper.find_chrome.return_value = "/chrome"
        opened = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ep, "_record_root",
                                  return_value=Path(tmp)):
            result = desktop_launch.open_dashboard(
                opener=opened.append, helper=helper, platform="win32",
                chooser=lambda profiles, platform: None)
            self.assertFalse(result["opened"])
            self.assertEqual(opened, [])


class UiContracts(unittest.TestCase):
    def test_extension_done_has_continue_and_change_profile(self):
        words = (ROOT / "web/src/components/ExtensionInstall.tsx") \
            .read_text("utf-8")
        self.assertIn("Add your CV and documents", words)
        self.assertIn("Change Chrome profile", words)
        self.assertIn("Pick your Chrome profile", words)
        self.assertIn("Which profile do you use for job sites?", words)
        self.assertIn("Open Manage extensions in my Chrome", words)
        setup = (ROOT / "web/src/pages/Setup.tsx").read_text("utf-8")
        self.assertIn('section: "documents"', setup)
        self.assertIn("Continue to Writer without a CV", setup)
        # A picked details section must not pin the screen.
        self.assertIn("prevCurrent", setup)
        # Documents Continue must move or say why not.
        self.assertIn("could not read any of them yet", setup)


if __name__ == "__main__":
    unittest.main()
