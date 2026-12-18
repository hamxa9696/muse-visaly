"""Extension placement helper: staging, clipboard, Chrome finding,
installed-check, and the honest Chrome limit in its words."""
import importlib.util
import json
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
        # Super simple wording: no jargon, exact code direction.
        self.assertIn("✓ Your folder is ready.", words)
        self.assertIn("The Visaly app shows you a code here on this screen.", words)
        self.assertIn("Paste the code in the box there. Click “Check and save code”.", words)
        self.assertIn("Allow Visaly on employer sites", words)
        for banned in ("Path copied", "pairing", "home folder"):
            self.assertNotIn(banned, words)

    def test_wrappers_exist_for_mac_and_windows(self):
        self.assertIn("place_extension.py",
                      (ROOT / "Place Extension.command").read_text("utf-8"))
        self.assertIn("place_extension.py",
                      (ROOT / "Place Extension.cmd").read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()


class PortalButton(unittest.TestCase):
    def test_store_url_validation(self):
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

    def test_prepare_store_mode_opens_nothing(self):
        from unittest import mock
        from ja import extension_place
        good = "https://chromewebstore.google.com/detail/visaly/" + "b" * 32
        with mock.patch.dict("os.environ",
                             {"VISALY_EXTENSION_STORE_URL": good}), \
                mock.patch.object(extension_place, "_helper") as helper:
            helper.return_value.find_chrome.return_value = "/chrome"
            result = extension_place.place(Path("/tmp"))
        self.assertEqual(result["mode"], "store")
        # Preparing never opens Chrome — not even the store listing.
        self.assertFalse(result["opened"])
        helper.return_value.open_extensions_page.assert_not_called()
        self.assertIn("Open Visaly in the Chrome Web Store",
                      result["steps"][0])

    def test_portal_endpoint_rejects_arbitrary_input_and_needs_header(self):
        app_py = (ROOT / "src/ja/web/app.py").read_text("utf-8")
        self.assertIn("/api/setup/extension/place", app_py)
        self.assertIn("/api/setup/extension/open", app_py)
        self.assertIn("/api/setup/extension/copy-path", app_py)
        self.assertIn("explicit_open", app_py)
        self.assertNotIn("force_open", app_py)
        self.assertIn("Nothing to choose here", app_py)
        # CSRF header gate covers /api/ (Bit 27), asserted in security tests
        self.assertIn('request.headers.get("x-visaly-app") != "1"', app_py)
        ui = (ROOT / "web/src/components/ExtensionInstall.tsx").read_text("utf-8")
        self.assertIn("Add Visaly to Chrome", ui)
        self.assertIn("Pick your Chrome profile", ui)
        for page in ("Setup.tsx", "Settings.tsx"):
            self.assertIn("ExtensionInstall",
                          (ROOT / "web/src/pages" / page).read_text("utf-8"))


def _chrome_root(tmp, profiles):
    """A fake Chrome user-data root. profiles: {directory: (name, prefs)}."""
    root = Path(tmp) / "Chrome"
    cache = {}
    for directory, (name, prefs) in profiles.items():
        folder = root / directory
        folder.mkdir(parents=True)
        cache[directory] = {"name": name,
                            "user_name": "secret@example.com",
                            "gaia_name": "Secret Person"}
        if prefs is not None:
            (folder / "Preferences").write_text(json.dumps(prefs), "utf-8")
    (root / "Local State").write_text(json.dumps(
        {"profile": {"info_cache": cache}}), "utf-8")
    return root


class ChromeProfiles(unittest.TestCase):
    def test_profiles_names_only_never_emails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _chrome_root(tmp, {
                "Profile 2": ("Work", {}), "Default": ("Personal", {}),
                "Profile 10": ("Jobs", {}), "Profile 1": ("Family", {})})
            profiles = place.chrome_profiles(roots=[root])
            self.assertEqual([p["directory"] for p in profiles],
                             ["Default", "Profile 1", "Profile 2",
                              "Profile 10"])
            self.assertEqual([p["name"] for p in profiles],
                             ["Personal", "Family", "Work", "Jobs"])
            self.assertNotIn("secret@example.com", json.dumps(profiles))
            self.assertNotIn("user_name", json.dumps(profiles))

    def test_profiles_fallback_without_local_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Chrome"
            for directory in ("Default", "Profile 3", "System Profile"):
                folder = root / directory
                folder.mkdir(parents=True)
                (folder / "Preferences").write_text("{}", "utf-8")
            profiles = place.chrome_profiles(roots=[root])
            self.assertEqual([p["directory"] for p in profiles],
                             ["Default", "Profile 3"])

    def test_validate_profile_rejects_injection(self):
        profiles = [{"directory": "Default", "name": "Personal"},
                    {"directory": "Profile 1", "name": "Work"}]
        self.assertEqual(place.validate_profile("Profile 1", profiles)
                         ["name"], "Work")
        for bad in ("Profile 9", "../Default", "Default --incognito",
                    "--user-data-dir=/tmp/x", "", None, "a/b", "a\\b"):
            self.assertIsNone(place.validate_profile(bad, profiles), bad)

    def test_developer_mode_reads_chosen_profile_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _chrome_root(tmp, {
                "Default": ("Personal",
                            {"extensions": {"ui": {"developer_mode": True}}}),
                "Profile 1": ("Work",
                              {"extensions": {"ui": {"developer_mode": False}}}),
                "Profile 2": ("Jobs", {})})
            self.assertIs(place.developer_mode("Default", roots=[root]), True)
            self.assertIs(place.developer_mode("Profile 1", roots=[root]), False)
            # No recorded choice: honestly unknown, never guessed.
            self.assertIsNone(place.developer_mode("Profile 2", roots=[root]))
            self.assertIsNone(place.developer_mode("../etc", roots=[root]))

    def test_launch_targets_exact_profile_mac_and_windows(self):
        for chrome in ("/Applications/Google Chrome.app/Contents/MacOS/"
                       "Google Chrome",
                       r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
            calls = []
            place.open_extensions_page(chrome, "Profile 1",
                                       runner=lambda c: calls.append(c))
            self.assertEqual(calls, [[chrome,
                                      "--profile-directory=Profile 1",
                                      "chrome://extensions"]])
        # Profile roots per system (Local State lives there).
        # Path separators differ on the machine running the test
        # (Windows uses backslashes even for Mac-shaped paths), so
        # compare with separators normalised — and simulate the
        # Windows shapes explicitly so Linux catches regressions.
        from pathlib import PureWindowsPath
        mac = place.chrome_profile_roots("mac", home="/Users/test")
        self.assertTrue(str(mac[0]).replace("\\", "/")
                        .endswith("Google/Chrome"))
        win = place.chrome_profile_roots(
            "windows", environ={"LOCALAPPDATA": r"C:\Users\test\AppData\Local"})
        self.assertTrue(str(win[0]).replace("\\", "/")
                        .endswith("User Data"))
        self.assertEqual(
            PureWindowsPath(r"C:\Users\test\AppData\Local")
            .joinpath("Google/Chrome/User Data").parts[-3:],
            ("Google", "Chrome", "User Data"))

    def test_installed_check_can_scope_to_chosen_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            staged = Path(tmp) / "Visaly-extension"
            root = _chrome_root(tmp, {"Default": ("Personal", None),
                                      "Profile 1": ("Work", None)})
            for directory in ("Default", "Profile 1"):
                (root / directory / "Secure Preferences").write_text(
                    json.dumps({"extensions": {"settings": {"abc": {
                        "path": str(staged), "state": 1,
                        "manifest": {"name": "Visaly form filler"}}}}}),
                    "utf-8")
            hits = place.installed_in_chrome(
                staged, roots=[root], profile_directory="Profile 1")
            self.assertEqual([h["profile"] for h in hits], ["Profile 1"])

    def test_steps_one_truthful_sequence_per_system(self):
        mac = "\n".join(place.steps(Path("/Users/t/Downloads/Visaly-extension"),
                                    True, "mac", "Work"))
        self.assertIn("Your “Work” profile opens.", mac)
        self.assertIn("Cmd+Shift+G, then Cmd+V, then Return", mac)
        self.assertIn("Turn ON “Developer mode”. Top right corner.", mac)
        self.assertIn("Click “Load unpacked”. Top left. A window opens.", mac)
        self.assertIn("5. Click Downloads on the left. Pick the folder named", mac)
        self.assertIn("Click “Select” one time.", mac)
        self.assertIn("1. Click “Get the folder ready”. Visaly makes a folder", mac)
        self.assertIn("in your Downloads.", mac)
        self.assertIn("It is named Visaly-extension.", mac)
        self.assertIn("✓ Your folder is ready.", mac)
        self.assertIn("6. Copy the code from the Visaly app. Paste it in", mac)
        self.assertIn("The Visaly app shows you a code here on this screen.", mac)
        self.assertIn("The code is in the box below.", mac)
        self.assertIn("Click “Copy the code”.", mac)
        self.assertIn("Go to the extension page. Chrome opened it for you.", mac)
        self.assertIn("Paste the code in the box there. Click “Check and save code”.", mac)
        win = "\n".join(place.steps(Path(r"C:\Users\t\Downloads\Visaly-extension"),
                                    True, "windows", "Work"))
        # Windows key wording: Enter, never Return.
        self.assertIn("then Enter", win)
        self.assertNotIn("Return", win)
        self.assertIn("Click “Select Folder” one time.", win)
        self.assertIn("Press Ctrl+V in the bottom box, then Enter.", win)
        for words in (mac, win):
            for banned in ("pairing", "Path copied", "home folder",
                           "not an upload", "write your name and email",
                           "three clicks"):
                self.assertNotIn(banned, words)


class GuidedPlace(unittest.TestCase):
    def _fake_helper(self, profiles):
        from unittest import mock
        helper = mock.Mock()
        helper.chrome_profiles.return_value = profiles
        helper.validate_profile.side_effect = place.validate_profile
        helper.find_chrome.return_value = "/chrome"
        helper.stage.return_value = Path("/tmp/Visaly-extension")
        helper.copy_to_clipboard.return_value = True
        helper.system_name.return_value = "mac"
        helper.launch_command.side_effect = place.launch_command
        helper.developer_mode.return_value = None
        helper.installed_in_chrome.return_value = []
        helper.folder_ready.return_value = True
        helper.open_extensions_page.return_value = None
        helper.show_folder_command.side_effect = place.show_folder_command
        return helper

    def test_several_profiles_asks_once_and_opens_nothing(self):
        from unittest import mock
        from ja import extension_place
        profiles = [{"directory": "Default", "name": "Personal"},
                    {"directory": "Profile 1", "name": "Work"}]
        helper = self._fake_helper(profiles)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(extension_place, "_helper",
                                  return_value=helper), \
                mock.patch.dict("os.environ", {}, clear=False):
            import os
            os.environ.pop("VISALY_EXTENSION_STORE_URL", None)
            result = extension_place.place(Path(tmp))
        self.assertEqual(result["mode"], "choose-profile")
        self.assertFalse(result["opened"])
        helper.open_extensions_page.assert_not_called()
        helper.stage.assert_not_called()

    def test_chosen_profile_remembered_and_prepare_opens_nothing(self):
        from unittest import mock
        from ja import extension_place
        profiles = [{"directory": "Default", "name": "Personal"},
                    {"directory": "Profile 1", "name": "Work"}]
        helper = self._fake_helper(profiles)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(extension_place, "_helper",
                                  return_value=helper):
            import os
            os.environ.pop("VISALY_EXTENSION_STORE_URL", None)
            result = extension_place.place(
                Path(tmp), profile_directory="Profile 1")
            self.assertFalse(result["opened"])
            helper.open_extensions_page.assert_not_called()
            # Remembered: directory + name only, never an email.
            saved = json.loads((Path(tmp) / "chrome-profile-choice.json")
                               .read_text("utf-8"))
            self.assertEqual(saved, {"directory": "Profile 1",
                                     "name": "Work"})
            # Preparing again and again still opens nothing.
            for _ in range(5):
                again = extension_place.place(Path(tmp))
                self.assertFalse(again["opened"])
            helper.open_extensions_page.assert_not_called()

    def test_only_explicit_button_opens_once_per_click(self):
        from unittest import mock
        from ja import extension_place
        profiles = [{"directory": "Default", "name": "Personal"},
                    {"directory": "Profile 1", "name": "Work"}]
        helper = self._fake_helper(profiles)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(extension_place, "_helper",
                                  return_value=helper):
            import os
            os.environ.pop("VISALY_EXTENSION_STORE_URL", None)
            folder = Path(tmp)
            extension_place.prepare(folder, profile_directory="Profile 1")
            # Polling/status/check-again paths never launch Chrome.
            for _ in range(3):
                extension_place.status(folder)
                extension_place.prepare(folder)
                extension_place.copy_folder_path(folder)
            helper.open_extensions_page.assert_not_called()
            # Without the explicit flag, the open path refuses.
            refused = extension_place.open_manage_extensions(folder)
            self.assertFalse(refused["opened"])
            helper.open_extensions_page.assert_not_called()
            # One explicit click = exactly one launch, exact profile.
            opened = extension_place.open_manage_extensions(
                folder, opener=lambda c: None, explicit=True)
            self.assertTrue(opened["opened"])
            helper.open_extensions_page.assert_called_once_with(
                "/chrome", "Profile 1", runner=mock.ANY,
                url="chrome://extensions")
            self.assertEqual(opened["launch"]["args"],
                             ["--profile-directory=Profile 1",
                              "chrome://extensions"])
            # Re-entering / polling / preparing after that: still one.
            extension_place.status(folder)
            extension_place.prepare(folder)
            self.assertEqual(helper.open_extensions_page.call_count, 1)
            # The launch record persists on disk (server restart proof)
            # and diagnostics carry no email.
            session = json.loads(
                (folder / "chrome-extension-install-session.json")
                .read_text("utf-8"))
            self.assertEqual(len(session["launches"]), 1)
            status = extension_place.status(folder)
            self.assertEqual(status["launch_count"], 1)
            self.assertIn("Work — Profile 1", status["diagnostics"])
            self.assertIn("--profile-directory=Profile 1",
                          status["diagnostics"])
            self.assertNotIn("@", status["diagnostics"])
            # A second click straight away opens NOTHING (cooldown):
            # double-clicks/polling storms cannot reopen Chrome.
            again = extension_place.open_manage_extensions(
                folder, opener=lambda c: None, explicit=True)
            self.assertFalse(again["opened"])
            self.assertTrue(again["already_open"])
            self.assertEqual(helper.open_extensions_page.call_count, 1)
            session = json.loads(
                (folder / "chrome-extension-install-session.json")
                .read_text("utf-8"))
            self.assertEqual(len(session["suppressed"]), 1)
            # After the cooldown, a fresh click opens once more.
            session["last_open"] = {k: 0 for k in session["last_open"]}
            (folder / "chrome-extension-install-session.json").write_text(
                json.dumps(session), "utf-8")
            extension_place.open_manage_extensions(
                folder, opener=lambda c: None, explicit=True)
            self.assertEqual(helper.open_extensions_page.call_count, 2)

    def test_invalid_profile_never_reaches_chrome(self):
        from unittest import mock
        from ja import extension_place
        profiles = [{"directory": "Default", "name": "Personal"}]
        helper = self._fake_helper(profiles)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(extension_place, "_helper",
                                  return_value=helper):
            result = extension_place.place(
                Path(tmp),
                profile_directory="Default --user-data-dir=/tmp/evil")
        self.assertFalse(result["opened"])
        helper.open_extensions_page.assert_not_called()

    def test_guide_state_advances_on_proof(self):
        from ja import extension_place
        base = {"folder_ready": True,
                "chosen_profile": {"directory": "Default", "name": "P"},
                "needs_profile_choice": False, "developer_mode": None,
                "installed": False, "installed_in_chosen": False,
                "paired": False, "permission_state": None,
                "store_url": None}
        self.assertEqual(extension_place.guide_state(base)["current"],
                         "developer")
        self.assertEqual(extension_place.guide_state(
            {**base, "developer_mode": True})["current"], "load")
        self.assertEqual(extension_place.guide_state(
            {**base, "developer_mode": True}, manual={"load"})["current"],
            "folder")
        installed = {**base, "installed": True, "installed_in_chosen": True}
        self.assertEqual(extension_place.guide_state(installed)["current"],
                         "pair")
        paired = {**installed, "paired": True}
        self.assertEqual(extension_place.guide_state(paired)["current"],
                         "allow")
        done = extension_place.guide_state(
            {**paired, "permission_state": "granted"})
        self.assertTrue(done["complete"])
        self.assertIsNone(done["current"])
        choosing = extension_place.guide_state(
            {**base, "chosen_profile": None, "needs_profile_choice": True})
        self.assertEqual(choosing["current"], "profile")
        # Step 1 first: no folder yet means prepare is current, even
        # before profile choice.
        self.assertEqual(extension_place.guide_state(
            {**base, "folder_ready": False})["current"], "prepare")
        self.assertEqual(extension_place.guide_state(
            {**base, "folder_ready": False, "chosen_profile": None,
             "needs_profile_choice": True})["current"], "prepare")

    def test_ui_contract_one_guide_screen_still_pictures(self):
        """Live frustration, corrected spec: the extension guide stays
        ONE screen in set-up (separate screens were the set-up steps).
        Pictures must never swap by themselves while reading — manual
        tabs only. Short lines, no paragraphs. Pictures labelled.
        Load-unpacked stuck checklist. Launch diagnostics with caller."""
        ui = (ROOT / "web/src/components/ExtensionInstall.tsx").read_text("utf-8")
        for banned in ("setInterval", "useFrame", "FrameTabs",
                       "data-route-frame", "data-folder-frame",
                       "animated picture", "Watch the",
                       "you only click Yes / Allow",
                       "write your name and email", "force_open"):
            self.assertNotIn(banned, ui)
        # One screen, one action list, manual picture tabs.
        self.assertIn('data-guide="one-screen"', ui)
        self.assertIn("PICTURE — turn Developer mode ON, top right", ui)
        self.assertIn("pointer-events-none", ui)
        self.assertIn("aria-pressed", ui)
        self.assertIn("The picture never changes by itself", ui)
        self.assertEqual(ui.count("data-picture="), 1)
        # Short plain lines naming every place to click.
        for words in ("Click “Get the folder ready”",
                      "Visaly makes a folder in your Downloads. It is named Visaly-extension.",
                      "✓ Your folder is ready.",
                      "Make the folder again", "Show me the folder",
                      "prepare-folder", "show-folder", "explicit_show",
                      "Pick the folder named Visaly-extension",
                      "Open Manage extensions in my Chrome", "explicit_open",
                      "Turn ON “Developer mode”", "Top right corner",
                      "Click “Load unpacked”", "Top left. A window opens.",
                      "Can't see it? Press Ctrl+V in the bottom box, then Enter.",
                      "Can't see it? Press Cmd+Shift+G, then Cmd+V, then Return.",
                      "Copy the code from the Visaly app. Paste it in the extension.",
                      "The Visaly app shows you a code here on this screen.",
                      "The code is in the box below.",
                      "Go to the extension page. Chrome opened it for you.",
                      "Paste the code in the box there. Click “Check and save code”.",
                      "Your code — from the Visaly app",
                      "Visaly app", "Extension page in Chrome",
                      "code in the Visaly app → box in the extension page",
                      "Paste the code from the Visaly app here",
                      "Click “Allow Visaly on employer sites”",
                      "Then click Allow.",
                      "Pick your Chrome profile",
                      "Copy for", "copy-path",
                      "Copy help report",
                      "useReducedMotion"):
            self.assertIn(words, ui)
        # Visaly buttons do not mimic Chrome's buttons.
        self.assertIn("A folder window opened", ui)
        self.assertNotIn('>Load unpacked</button>', ui)
        # Stuck checklist for "Load unpacked did nothing".
        for words in ("did nothing?", "Are you on",
                      "Is <strong>Developer mode ON</strong>",
                      "behind Chrome", "cannot be clicked",
                      "Do not sign in"):
            self.assertIn(words, ui)
        guide = (ROOT / "src/ja/setupguide.py").read_text("utf-8")
        self.assertNotIn("you click Allow", guide)
        self.assertIn("Load unpacked", guide)
        # Guide lives on its own dedicated set-up screen, not stacked
        # under the welcome map.
        setup = (ROOT / "web/src/pages/Setup.tsx").read_text("utf-8")
        self.assertEqual(setup.count("<ExtensionInstall"), 1)

    def test_every_browser_launch_is_recorded_with_caller(self):
        from ja import extension_place
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            extension_place.record_launch(
                folder, "portal button: Open Manage extensions",
                ["--profile-directory=Profile 1", "chrome://extensions"],
                url="chrome://extensions", profile_directory="Profile 1")
            extension_place.record_launch(
                folder, "walker: open filled form",
                ["--user-data-dir=/home/x/job-apply-data/browser/profile",
                 "https://employer.example/apply?token=secret"],
                url="https://employer.example/apply?token=secret")
            text = extension_place.diagnostics(folder, profiles=[],
                                               chosen=None)
            self.assertIn("caller=portal button", text)
            self.assertIn("caller=walker: open filled form", text)
            self.assertIn("Times Visaly opened a browser: 2", text)
            # Evidence, not a leak: no employer page, no token, no paths.
            self.assertNotIn("employer.example", text)
            self.assertNotIn("secret", text)
            self.assertNotIn("/home/x", text)
        # Canonical record: candidate folder, no folder and the
        # script all land in the one data-root record; a legacy
        # candidate-folder record is merged, not lost; a missing
        # record is created and diagnostics say so plainly.
        import os
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            candidate = root / "candidates" / "person"
            candidate.mkdir(parents=True)
            legacy = {"created_at": "2026-12-17T00:00:00+00:00",
                      "launches": [{"at": "2026-12-17T01:00:00+00:00",
                                    "caller": "legacy portal button",
                                    "args": ["chrome://extensions"],
                                    "url": "chrome://extensions",
                                    "profile_directory": "Profile 2"}]}
            (candidate / "chrome-extension-install-session.json").write_text(
                json.dumps(legacy), "utf-8")
            with mock.patch.dict(os.environ, {"JA_DATA_HOME": str(root)}):
                text = extension_place.diagnostics(
                    candidate, profiles=[], chosen=None)
                self.assertIn("Launch record was missing; created now",
                              text)
                self.assertIn("caller=legacy portal button", text)
                self.assertIn("chrome-extension-install-session.json", text)
                self.assertTrue(
                    (root / "chrome-extension-install-session.json")
                    .is_file())
                # Second look: record exists, kept-since is stated,
                # and a launch recorded via the candidate folder is
                # the same record the data root reads back.
                extension_place.record_launch(
                    candidate, "portal button: Open Manage extensions",
                    ["--profile-directory=Profile 2",
                     "chrome://extensions"],
                    url="chrome://extensions",
                    profile_directory="Profile 2")
                again = extension_place.diagnostics(
                    None, profiles=[], chosen=None)
                self.assertIn("Launch record kept since:", again)
                self.assertIn("Times Visaly opened a browser: 2", again)
        # Picker evidence from Local State: names only, no emails.
        with tempfile.TemporaryDirectory() as tmp:
            root = _chrome_root(tmp, {"Default": ("Personal", {}),
                                      "Profile 2": ("Work", {})})
            state = json.loads((root / "Local State").read_text("utf-8"))
            state["browser"] = {"show_profile_picker_on_startup": True}
            state["profile"]["last_active_profiles"] = ["Profile 2",
                                                        "Default"]
            state["profile"]["last_used"] = "Profile 2"
            (root / "Local State").write_text(json.dumps(state), "utf-8")
            info = place.chrome_picker_info(roots=[root])
            self.assertIs(info["show_picker_on_startup"], True)
            self.assertEqual([p["name"] for p in info["last_active"]],
                             ["Work", "Personal"])
            self.assertEqual(info["last_used"]["directory"], "Profile 2")
            self.assertNotIn("secret@example.com", json.dumps(info))
        # Official desktop launcher ships in-repo and records itself;
        # untracked local launchers bypass the record (documented).
        launcher = (ROOT / "scripts" / "launch_desktop.pyw").read_text("utf-8")
        self.assertIn("desktop_launch", launcher)
        self.assertIn("not supported", launcher)
        self.assertIn("desktop launcher: open Visaly dashboard",
                      (ROOT / "src/ja/desktop_launch.py").read_text("utf-8"))
        # Every launch path in the codebase records itself.
        for rel, caller in (
                ("src/ja/web/handoff.py", "walker: open filled form"),
                ("src/ja/web/handoff.py", "walker: resume after sign-in"),
                ("src/ja/web/app.py", "desktop_launch.open_dashboard"),
                ("scripts/place_extension.py", "script: place_extension.py")):
            self.assertIn(caller, (ROOT / rel).read_text("utf-8"), rel)

    def test_prepare_folder_stages_verifies_no_clipboard_and_failure_is_plain(self):
        from ja import extension_place
        helper = self._fake_helper(
            [{"directory": "Default", "name": "Personal"}])
        with tempfile.TemporaryDirectory() as tmp:
            result = extension_place.prepare_folder(Path(tmp), helper=helper)
            self.assertTrue(result["folder_ready"])
            self.assertFalse(result["opened"])
            self.assertEqual(result["folder_name"], "Visaly-extension")
            helper.stage.assert_called_once_with()
            helper.folder_ready.assert_called_once()
            # str(Path(...)) uses backslashes on Windows; the staged
            # folder value is the same either way.
            # Bit 58: preparing must not overwrite a copied code.
            helper.copy_to_clipboard.assert_not_called()
            self.assertFalse(result["path_copied"])
            helper.open_extensions_page.assert_not_called()
            # Failure: one short line, no traceback, nothing opened.
            helper.stage.side_effect = OSError("disk full at /home/x")
            failed = extension_place.prepare_folder(Path(tmp), helper=helper)
            self.assertFalse(failed["folder_ready"])
            self.assertIn("could not make the folder", failed["error"])
            self.assertNotIn("/home/x", failed["error"])
            self.assertNotIn("Traceback", failed["error"])

    def test_folder_ready_detection_is_read_only_proof(self):
        with tempfile.TemporaryDirectory() as tmp:
            staged = place.stage(Path(tmp) / "Visaly-extension")
            self.assertTrue(place.folder_ready(staged))
            (staged / "popup.js").unlink()
            self.assertFalse(place.folder_ready(staged))
            self.assertFalse(place.folder_ready(Path(tmp) / "missing"))

    def test_show_folder_only_on_explicit_click_and_recorded(self):
        from ja import extension_place
        helper = self._fake_helper(
            [{"directory": "Default", "name": "Personal"}])
        # Mac reveals selected in Finder; Windows in File Explorer.
        self.assertEqual(
            place.show_folder_command("mac", "/Users/t/Visaly-extension"),
            ["open", "-R", "/Users/t/Visaly-extension"])
        self.assertEqual(
            place.show_folder_command(
                "windows", r"C:\Users\t\Visaly-extension"),
            ["explorer", r"/select,C:\Users\t\Visaly-extension"])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            refused = extension_place.show_folder(folder, helper=helper)
            self.assertFalse(refused["opened"])
            opened = []
            result = extension_place.show_folder(
                folder, explicit=True, runner=opened.append, helper=helper)
            self.assertTrue(result["opened"], result)
            self.assertEqual(len(opened), 1)
            self.assertEqual(opened[0][0], "open")
            self.assertEqual(opened[0][1], "-R")
            text = extension_place.diagnostics(folder, profiles=[],
                                               chosen=None, helper=helper)
            self.assertIn("caller=portal button: Show me the folder", text)
            # Not ready yet: plain refusal, no window.
            helper.folder_ready.return_value = False
            not_ready = extension_place.show_folder(
                folder, explicit=True, runner=opened.append, helper=helper)
            self.assertFalse(not_ready["opened"])
            self.assertIn("Get the folder ready first", not_ready["error"])
            self.assertEqual(len(opened), 1)


class StorePack(unittest.TestCase):
    def test_pack_script_and_copy_exist_and_verify(self):
        import importlib.util as iu
        spec = iu.spec_from_file_location(
            "package_store_extension",
            ROOT / "scripts" / "package_store_extension.py")
        pack = iu.module_from_spec(spec)
        spec.loader.exec_module(pack)
        with tempfile.TemporaryDirectory() as tmp:
            import zipfile
            good = Path(tmp) / "good.zip"
            with zipfile.ZipFile(good, "w") as bundle:
                for name in pack.EXPECTED:
                    bundle.writestr(name, (ROOT / "extension" / name)
                                    .read_bytes())
            self.assertEqual(pack.verify(good), [])
            bad = Path(tmp) / "bad.zip"
            with zipfile.ZipFile(bad, "w") as bundle:
                bundle.writestr("manifest.json", json.dumps(
                    {"manifest_version": 2, "name": "X",
                     "version": "1", "description": "d",
                     "host_permissions": ["https://*/*"]}))
            problems = pack.verify(bad)
            self.assertTrue(any("manifest_version" in p for p in problems))
            self.assertTrue(any("localhost-only" in p for p in problems))
        for name in ("listing.md", "privacy-policy.md",
                     "reviewer-notes.md", "screenshot-checklist.md"):
            text = (ROOT / "extension" / "store" / name).read_text("utf-8")
            self.assertGreater(len(text), 200, name)
        listing = (ROOT / "extension" / "store" / "listing.md").read_text("utf-8")
        self.assertIn("Unlisted", listing)
        self.assertIn("never presses Submit", listing)
        pack_doc = (ROOT / "docs" / "CHROME-WEB-STORE-PACK.md").read_text("utf-8")
        self.assertIn("developer account", pack_doc)
        self.assertIn("one-time", pack_doc)
        self.assertIn("Unlisted", pack_doc)


class PreProfilePairing(unittest.TestCase):
    def test_pairing_code_before_candidate_and_rotation_kills_it(self):
        import os
        from unittest import mock
        from ja.web import handoff, state
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"JA_DATA_HOME": tmp}), \
                mock.patch.object(state, "folder",
                                  side_effect=ValueError("no candidate")):
            code = handoff.token(None)
            self.assertTrue(code)
            self.assertTrue(handoff.known(code))
            self.assertFalse(handoff.known("wrong"))
            # Hello proof is recorded and readable pre-profile.
            self.assertTrue(handoff.hello(
                "extension", code,
                permission={"state": "granted", "https": True,
                            "tabs": True, "canAutoFill": True}))
            self.assertTrue(handoff.extension_seen(None).get("at"))
            handoff.rotate_token(Path(tmp) / "candidate")
            self.assertFalse(handoff.known(code))


class StaleCopyRepair(unittest.TestCase):
    """Bit 50 live bug: user reloaded/reinstalled, still dead buttons.
    Chrome was loading an old Visaly-extension folder (home/Desktop)
    while staging updated only Downloads, so the reload arrow kept
    the broken script. Staging must update every known location and
    the exact folder Chrome records, hash-verified."""

    def _old_copy(self, folder):
        folder.mkdir(parents=True)
        (folder / "manifest.json").write_text(json.dumps(
            {"name": "Visaly form filler", "manifest_version": 3,
             "version": "0.48.1"}), "utf-8")
        (folder / "build.json").write_text(
            json.dumps({"build": "bit48-1"}), "utf-8")
        (folder / "options.js").write_text(
            "const banner = 1; const banner = 2; // broken old script\n",
            "utf-8")
        (folder / "my-notes.txt").write_text("keep me", "utf-8")
        return folder

    def test_stage_all_updates_every_location_and_keeps_user_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            downloads = self._old_copy(root / "Downloads" / "Visaly-extension")
            desktop = self._old_copy(root / "Desktop" / "Visaly-extension")
            home = self._old_copy(root / "Visaly-extension")
            appdata = self._old_copy(
                root / "job-apply-data" / "Visaly-extension")
            locations = [("Downloads", downloads), ("Desktop", desktop),
                         ("your home folder", home),
                         ("Visaly's data folder", appdata)]
            # Old copies are complete-looking but NOT ready.
            self.assertFalse(place.folder_ready(home))
            primary, report = place.stage_all(locations, roots=[])
            self.assertEqual(primary, downloads)
            for folder in (downloads, desktop, home, appdata):
                self.assertEqual(place.folder_build(folder),
                                 place.expected_build())
                self.assertTrue(place.folder_hashes_ok(folder))
                self.assertTrue(place.folder_ready(folder))
                # Nothing of the person's was deleted.
                self.assertEqual((folder / "my-notes.txt")
                                 .read_text("utf-8"), "keep me")
                self.assertNotIn("broken old script",
                                 (folder / "options.js").read_text("utf-8"))
            self.assertTrue(all(e["current"] and e["updated"]
                                for e in report))

    def test_stage_all_creates_downloads_when_none_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            locations = [("Downloads", root / "Downloads" / "Visaly-extension"),
                         ("Desktop", root / "Desktop" / "Visaly-extension")]
            primary, report = place.stage_all(locations, roots=[])
            self.assertEqual(primary, locations[0][1])
            self.assertTrue(place.folder_ready(primary))
            self.assertFalse(locations[1][1].exists())

    def test_repair_locations_include_chrome_recorded_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chrome = root / "Chrome"
            profile = chrome / "Default"
            profile.mkdir(parents=True)
            loaded = self._old_copy(root / "somewhere" / "Visaly-extension")
            store = root / "Chrome" / "Default" / "Extensions" / "abc" / "1.0"
            store.mkdir(parents=True)
            (profile / "Secure Preferences").write_text(json.dumps({
                "extensions": {"settings": {
                    "aaa": {"path": str(loaded), "state": 1,
                            "manifest": {"name": "Visaly form filler"}},
                    "bbb": {"path": str(store), "state": 1,
                            "manifest": {"name": "Visaly form filler"}}}}}),
                "utf-8")
            locations = [("Downloads",
                          root / "Downloads" / "Visaly-extension")]
            places = place.repair_locations(locations, roots=[chrome])
            paths = [str(p) for _label, p in places]
            self.assertIn(str(loaded), paths)       # the live old copy
            self.assertNotIn(str(store), paths)     # store copy untouched
            primary, _report = place.stage_all(locations, roots=[chrome])
            self.assertTrue(place.folder_ready(loaded))
            self.assertTrue(place.folder_ready(primary))

    def test_status_names_mismatch_and_repair_needs_explicit_click(self):
        from unittest import mock
        from ja import extension_place
        helper = mock.Mock()
        helper.chrome_profiles.return_value = [
            {"directory": "Default", "name": "Personal"}]
        helper.validate_profile.side_effect = place.validate_profile
        helper.find_chrome.return_value = "/chrome"
        helper.stage.return_value = Path("/tmp/Visaly-extension")
        helper.copy_to_clipboard.return_value = True
        helper.system_name.return_value = "mac"
        helper.launch_command.side_effect = place.launch_command
        helper.developer_mode.return_value = True
        helper.installed_in_chrome.return_value = [
            {"profile": "Default", "id": "aaa",
             "path": "/Users/x/Visaly-extension", "state": 1}]
        helper.folder_ready.return_value = True
        helper.expected_build.return_value = "bit51-1"
        helper.folder_build.return_value = "bit48-1"
        helper.staged_builds.return_value = [
            {"where": "Downloads", "exists": True,
             "build": "bit51-1", "current": True},
            {"where": "your home folder", "exists": True,
             "build": "bit48-1", "current": False}]
        import os
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"JA_DATA_HOME": tmp}), \
                mock.patch.object(extension_place, "_helper",
                                  return_value=helper), \
                mock.patch.object(extension_place, "_seen",
                                  return_value={"at": "t",
                                                "build": "bit48-1",
                                                "permission": {}}):
            value = extension_place.status(Path(tmp))
            self.assertTrue(value["build_mismatch"])
            self.assertTrue(value["repair_needed"])
            self.assertEqual(value["expected_build"], "bit51-1")
            self.assertIn("OLD — needs repair", value["diagnostics"])
            # No explicit click: nothing staged, nothing opened.
            refused = extension_place.repair(Path(tmp))
            self.assertFalse(refused["opened"])
            helper.stage.assert_not_called()
            opened = []
            helper.open_extensions_page.side_effect = \
                lambda *a, **kw: opened.append((a, kw))
            result = extension_place.repair(Path(tmp), explicit=True)
            helper.stage.assert_called_once_with()
            self.assertTrue(result["opened"], result)
            self.assertEqual(len(opened), 1)
            words = "\n".join(result["steps"])
            self.assertIn("Remove", words)
            self.assertIn("Load unpacked", words)
            self.assertIn("buttons ready", words)
            self.assertIn("bit51-1", words)
