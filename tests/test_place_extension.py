"""Extension placement helper: staging, clipboard, Chrome finding,
installed-check, and the honest Chrome limit in its words."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "place_extension", ROOT / "scripts" / "place_extension.py")
place = importlib.util.module_from_spec(spec)
spec.loader.exec_module(place)


class PlaceExtension(unittest.TestCase):
    def test_stage_copies_verified_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            staged = place.stage(Path(tmp) / "Visaly-extension")
            manifest = json.loads((staged / "manifest.json").read_text("utf-8"))
            self.assertEqual(manifest["name"], "Visaly form filler")
            for name in place.FILES:
                self.assertTrue((staged / name).is_file(), name)

    def test_chrome_places_mac_and_windows(self):
        mac = place.chrome_candidates("mac", home="/Users/test",
                                      which=lambda _: None)
        self.assertTrue(any("/Applications/Google Chrome.app" in p for p in mac))
        win = place.chrome_candidates(
            "windows", home="C:/Users/test",
            environ={"LOCALAPPDATA": "C:/Users/test/AppData/Local"},
            which=lambda _: None)
        self.assertTrue(any(p.endswith("chrome.exe") for p in win))
        self.assertTrue(any("AppData" in p for p in win))

    def test_clipboard_per_system(self):
        calls = []
        def runner(cmd, **kw):
            calls.append((cmd, kw.get("input")))
        self.assertTrue(place.copy_to_clipboard(
            "/tmp/x", "mac", runner=runner, which=lambda c: "/usr/bin/" + c))
        self.assertEqual(calls[0][0], ["pbcopy"])
        calls.clear()
        self.assertTrue(place.copy_to_clipboard(
            "C:\\x", "windows", runner=runner, which=lambda c: c))
        self.assertEqual(calls[0][0], ["clip"])
        self.assertFalse(place.copy_to_clipboard(
            "/tmp/x", "other", runner=runner, which=lambda c: None))

    def test_open_and_test_profile_commands(self):
        calls = []
        place.open_extensions_page("/chrome", runner=lambda cmd: calls.append(cmd))
        self.assertEqual(calls[0], ["/chrome", "chrome://extensions"])
        with tempfile.TemporaryDirectory() as tmp:
            place.launch_test_profile("/chrome", Path(tmp) / "ext",
                                      profile=Path(tmp) / "prof",
                                      runner=lambda cmd: calls.append(cmd))
        joined = " ".join(calls[1])
        self.assertIn("--load-extension=", joined)
        self.assertIn("--user-data-dir=", joined)

    def test_installed_check_reads_chrome_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Chrome"
            profile = root / "Default"
            profile.mkdir(parents=True)
            staged = Path(tmp) / "Visaly-extension"
            (profile / "Secure Preferences").write_text(json.dumps({
                "extensions": {"settings": {"abc123": {
                    "path": str(staged), "state": 1,
                    "manifest": {"name": "Visaly form filler"}}}}}), "utf-8")
            hits = place.installed_in_chrome(staged, roots=[root])
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["profile"], "Default")
            self.assertEqual(place.installed_in_chrome(
                Path(tmp) / "elsewhere", roots=[Path(tmp) / "nope"]), [])

    def test_steps_say_the_honest_limit_plainly(self):
        words = "\n".join(place.steps(Path("/tmp/Visaly-extension"), True))
        self.assertIn("Developer mode", words)
        self.assertIn("Load unpacked", words)
        self.assertIn("already copied", words)
        self.assertIn("does not let any script install", words)
        self.assertIn("Allow Visaly on employer sites", words)

    def test_wrappers_exist_for_mac_and_windows(self):
        self.assertIn("place_extension.py",
                      (ROOT / "Place Extension.command").read_text("utf-8"))
        self.assertIn("place_extension.py",
                      (ROOT / "Place Extension.cmd").read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()


class PortalButton(unittest.TestCase):
    def test_store_url_validation(self):
        import os
        from ja import extension_place
        good = "https://chromewebstore.google.com/detail/visaly-form-filler/" + "a" * 32
        self.assertEqual(extension_place.store_url(
            environ={"VISALY_EXTENSION_STORE_URL": good}), good)
        for bad in ["http://chromewebstore.google.com/detail/x/" + "a" * 32,
                    "https://evil.example/detail/x/" + "a" * 32,
                    "https://chromewebstore.google.com/detail/x/short",
                    "https://user:pw@chromewebstore.google.com/detail/x/" + "a" * 32]:
            self.assertIsNone(extension_place.store_url(
                environ={"VISALY_EXTENSION_STORE_URL": bad}), bad)

    def test_place_store_mode_opens_listing_only(self):
        from unittest import mock
        from ja import extension_place
        good = "https://chromewebstore.google.com/detail/visaly/" + "b" * 32
        calls = []
        with mock.patch.dict("os.environ",
                             {"VISALY_EXTENSION_STORE_URL": good}), \
                mock.patch.object(extension_place, "_helper") as helper:
            helper.return_value.find_chrome.return_value = "/chrome"
            result = extension_place.place(
                Path("/tmp"), opener=lambda cmd: calls.append(cmd))
        self.assertEqual(result["mode"], "store")
        self.assertEqual(calls, [["/chrome", good]])
        self.assertIn("Add to Chrome", result["steps"][0])

    def test_portal_endpoint_rejects_arbitrary_input_and_needs_header(self):
        app_py = (ROOT / "src/ja/web/app.py").read_text("utf-8")
        self.assertIn("/api/setup/extension/place", app_py)
        self.assertIn("Nothing to choose here", app_py)
        # CSRF header gate covers /api/ (Bit 27), asserted in security tests
        self.assertIn('request.headers.get("x-visaly-app") != "1"', app_py)
        ui = (ROOT / "web/src/components/ExtensionInstall.tsx").read_text("utf-8")
        self.assertIn("Add Visaly to Chrome", ui)
        self.assertIn("cannot silently install", ui)
        for page in ("Setup.tsx", "Settings.tsx"):
            self.assertIn("ExtensionInstall",
                          (ROOT / "web/src/pages" / page).read_text("utf-8"))
