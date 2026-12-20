"""Desktop app build + launcher contract (Mac bundle, Windows
app-mode window), with every external tool mocked: swiftc, sips,
iconutil, codesign and browser discovery never really run here.

Pinned: bundle structure/plist/config from the real sources, icon
from web/public/icon-512.png (icns via tools, PNG/ICO embedding
otherwise), shell-launcher fallback with a plain warning, update
preserving data outside the bundle, app-mode --app window with a
validated profile only (fail closed, single-flight, hidden server
child unchanged), Edge only when Chrome is absent, Mac app
preference, and installer wiring.
"""
import json
import os
import plistlib
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from ja import desktop_app, desktop_launch  # noqa: E402

PNG = (ROOT / "web" / "public" / "icon-512.png").read_bytes()


def fake_tools(available, fail=()):
    """which() + runner() doubles. The runner creates the output
    file each real tool would (-o/--out/last iconset member) so the
    build's existence checks run for real."""
    calls = []

    def which(name):
        return f"/usr/bin/{name}" if name in available else None

    def runner(command, **kwargs):
        calls.append(command)
        tool = Path(command[0]).name
        if tool in fail:
            return SimpleNamespace(returncode=1, stdout="",
                                   stderr="boom")
        out = None
        for flag in ("-o", "--out"):
            if flag in command:
                out = Path(command[command.index(flag) + 1])
        if tool == "swiftc":
            out = Path(command[command.index("-o") + 1])
        if out is not None:
            out.parent.mkdir(parents=True, exist_ok=True)
            if tool == "swiftc":
                # Mach-O magic: native proof checks it (Bit 78).
                out.write_bytes(b"\xcf\xfa\xed\xfe" + b"native")
            else:
                out.write_bytes(b"built-by-" + tool.encode())
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    return which, runner, calls


class IconTests(unittest.TestCase):
    def test_real_png_is_512(self):
        self.assertEqual(desktop_app.png_size(PNG), (512, 512))
        with self.assertRaises(ValueError):
            desktop_app.png_size(b"not a png at all........")

    def test_ico_embeds_the_actual_png(self):
        ico = desktop_app.ico_bytes(PNG)
        reserved, kind, count = struct.unpack("<HHH", ico[:6])
        self.assertEqual((reserved, kind, count), (0, 1, 1))
        width, height, _pal, _res, planes, bits, size, offset = \
            struct.unpack("<BBBBHHII", ico[6:22])
        self.assertEqual((width, height), (0, 0))  # 0 = 256+
        self.assertEqual((planes, bits), (1, 32))
        self.assertEqual(size, len(PNG))
        self.assertEqual(ico[offset:offset + size], PNG)

    def test_write_windows_icon_and_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "Visaly.ico"
            self.assertEqual(
                desktop_app.main(["windows-icon", "--out", str(out)]),
                0)
            self.assertTrue(out.read_bytes().endswith(PNG[-64:]))
            missing = desktop_app.main(
                ["windows-icon", "--out", str(out),
                 "--repo", tmp])
            self.assertEqual(missing, 1)


class AppModeTests(unittest.TestCase):
    def test_command_is_app_window_with_profile(self):
        self.assertEqual(
            desktop_app.app_mode_command(
                "chrome.exe", "Profile 2", "http://127.0.0.1:8765"),
            ["chrome.exe", "--profile-directory=Profile 2",
             "--app=http://127.0.0.1:8765"])

    def test_fail_closed_without_validated_profile_or_localhost(self):
        for browser, profile, url in (
                ("chrome.exe", None, "http://127.0.0.1:8765"),
                ("chrome.exe", "", "http://127.0.0.1:8765"),
                ("chrome.exe", "../evil", "http://127.0.0.1:8765"),
                ("chrome.exe", "Guest Profile",
                 "http://127.0.0.1:8765"),
                (None, "Default", "http://127.0.0.1:8765"),
                ("chrome.exe", "Default", "https://example.com")):
            with self.assertRaises(ValueError):
                desktop_app.app_mode_command(browser, profile, url)

    def test_edge_discovery_and_profiles_names_only(self):
        env = {"LOCALAPPDATA": r"C:\Users\person\AppData\Local",
               "PROGRAMFILES(X86)": r"C:\Program Files (x86)"}
        found = desktop_app.find_edge(
            "win32", environ=env, which=lambda _n: None,
            exists=lambda p: p.endswith("msedge.exe")
            and "Program Files (x86)" in p)
        self.assertIn("Microsoft", found)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Default").mkdir()
            (root / "Local State").write_text(json.dumps({"profile": {
                "info_cache": {"Default": {
                    "name": "Person",
                    "user_name": "secret@example.com"}}}}), "utf-8")
            profiles = desktop_app.edge_profiles(roots=[root])
        self.assertEqual(profiles,
                         [{"directory": "Default", "name": "Person"}])
        self.assertNotIn("secret@example.com", json.dumps(profiles))


class MacBuildTests(unittest.TestCase):
    def build(self, tmp, available, fail=(), **kwargs):
        which, runner, calls = fake_tools(available, fail)
        dest = Path(tmp) / "Applications" / "Visaly.app"
        result = desktop_app.build_macos_app(
            dest=dest, repo=ROOT, python="/venv/bin/python",
            runner=runner, which=which, arch="arm64", **kwargs)
        return dest, result, calls

    def test_native_bundle_structure_config_and_icon(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest, result, calls = self.build(
                tmp, {"swiftc", "sips", "iconutil", "codesign"})
            self.assertTrue(result["native"])
            self.assertEqual(result["icon"], "icns")
            self.assertEqual(result["warnings"], [])
            contents = dest / "Contents"
            exe = contents / "MacOS" / "Visaly"
            if sys.platform != "win32":  # Windows has no exec bit to read
                self.assertTrue(exe.stat().st_mode & stat.S_IXUSR)
            self.assertTrue((contents / "Resources"
                             / "Visaly.icns").is_file())
            plist = plistlib.loads(
                (contents / "Info.plist").read_bytes())
            self.assertEqual(plist["CFBundleExecutable"], "Visaly")
            self.assertEqual(plist["CFBundleIconFile"], "Visaly.icns")
            self.assertEqual(plist["CFBundleName"], "Visaly")
            self.assertTrue(plist["NSAppTransportSecurity"]
                            ["NSAllowsLocalNetworking"])
            config = json.loads((contents / "Resources"
                                 / "visaly-config.json")
                                .read_text("utf-8"))
            self.assertEqual(config["repo"], str(ROOT))
            self.assertEqual(config["python"], "/venv/bin/python")
            self.assertEqual(config["port"], 8765)
            self.assertTrue(config["native"])
            tools = [Path(c[0]).name for c in calls]
            self.assertIn("swiftc", tools)
            self.assertIn("iconutil", tools)
            self.assertIn("codesign", tools)
            swiftc = calls[tools.index("swiftc")]
            self.assertIn("arm64-apple-macosx11.3", swiftc)
            self.assertIn(str(ROOT / "desktop/macos/Visaly.swift"),
                          swiftc)
            # No staging leftovers beside the bundle.
            self.assertEqual(
                [p.name for p in dest.parent.iterdir()], ["Visaly.app"])

    def test_fallback_without_swiftc_still_builds_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest, result, _calls = self.build(tmp, set())
            self.assertFalse(result["native"])
            self.assertEqual(result["icon"], "png")
            self.assertTrue(any("swiftc was not found" in w
                                for w in result["warnings"]))
            self.assertTrue(any("sips/iconutil" in w
                                for w in result["warnings"]))
            resources = dest / "Contents" / "Resources"
            self.assertEqual((resources / "Visaly.png").read_bytes(),
                             PNG)
            self.assertIn("xcode-select --install",
                          (resources / "FALLBACK.txt")
                          .read_text("utf-8"))
            launcher = (dest / "Contents" / "MacOS" / "Visaly") \
                .read_text("utf-8")
            self.assertIn("ja.desktop_launch", launcher)
            self.assertIn("VISALY_NO_MAC_APP=1", launcher)
            self.assertIn("osascript", launcher)
            config = json.loads((resources / "visaly-config.json")
                                .read_text("utf-8"))
            self.assertFalse(config["native"])

    def test_swiftc_failure_falls_back_with_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            _dest, result, _calls = self.build(
                tmp, {"swiftc", "sips", "iconutil"}, fail={"swiftc"})
            self.assertFalse(result["native"])
            self.assertEqual(result["icon"], "icns")
            self.assertTrue(any("NOT BUILT" in w and "boom" in w
                                for w in result["warnings"]))
            self.assertEqual(result["compile_error"], "boom")
            note = (_dest / "Contents" / "Resources"
                    / "FALLBACK.txt").read_text("utf-8")
            self.assertIn("Compiler error: boom", note)

    def test_update_replaces_bundle_preserves_data_outside(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest, _r, _c = self.build(tmp, set())
            data = Path(tmp) / "job-apply-data" / "keep.txt"
            data.parent.mkdir(parents=True)
            data.write_text("candidate data", "utf-8")
            stale = dest / "Contents" / "Resources" / "stale.txt"
            stale.write_text("old build", "utf-8")
            _dest, result, _c = self.build(
                tmp, {"swiftc", "sips", "iconutil"}, port=9999)
            self.assertTrue(result["native"])
            self.assertFalse(stale.exists())
            self.assertEqual(data.read_text("utf-8"),
                             "candidate data")
            config = json.loads((dest / "Contents" / "Resources"
                                 / "visaly-config.json")
                                .read_text("utf-8"))
            self.assertEqual(config["port"], 9999)

    def test_refuses_non_bundle_and_symlink_destinations(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "Visaly.app"
            dest.mkdir()
            (dest / "mine.txt").write_text("keep", "utf-8")
            which, runner, _c = fake_tools(set())
            with self.assertRaises(ValueError):
                desktop_app.build_macos_app(
                    dest=dest, repo=ROOT, runner=runner, which=which)
            self.assertEqual((dest / "mine.txt").read_text("utf-8"),
                             "keep")
            link = Path(tmp) / "elsewhere" / "Visaly.app"
            link.parent.mkdir()
            try:
                link.symlink_to(dest)
            except OSError:
                self.skipTest("symlinks unavailable")
            with self.assertRaises(ValueError):
                desktop_app.build_macos_app(
                    dest=link, repo=ROOT, runner=runner, which=which)

    def test_swift_and_plist_source_contracts(self):
        swift = (ROOT / "desktop/macos/Visaly.swift").read_text("utf-8")
        for needle in ("WKWebView", "127.0.0.1", "NSWorkspace",
                       "--ensure-server-only", "visaly-config",
                       "buildMenu", "decidePolicyFor",
                       "createWebViewWith"):
            self.assertIn(needle, swift)
        # Bit 78: shouldPerformDownload is on the navigation
        # ACTION (macOS 11.3+), never the response — the wrong
        # receiver compiled nowhere and silently fell back.
        self.assertIn("navigationAction.shouldPerformDownload", swift)
        self.assertNotIn("navigationResponse.shouldPerformDownload",
                         swift)
        self.assertIn("Content-Disposition", swift)
        plist = (ROOT / "desktop/macos/Info.plist").read_text("utf-8")
        self.assertIn("<string>11.3</string>", plist)
        template = (ROOT / "desktop/macos/Info.plist") \
            .read_text("utf-8")
        rendered = desktop_app.render_info_plist(template)
        self.assertNotIn("__VISALY_", rendered)


class FakeHelper:
    def __init__(self, profiles, chrome="chrome.exe"):
        self._profiles, self._chrome = profiles, chrome

    def chrome_profiles(self):
        return self._profiles

    def find_chrome(self):
        return self._chrome

    def system_name(self):
        return "windows"


class LauncherWindowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(
            os.environ, {"JA_DATA_HOME": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.opened = []

    def opener(self, command, **kwargs):
        self.opened.append((command, kwargs))

    def test_chrome_app_mode_window_single_flight(self):
        helper = FakeHelper([{"directory": "Profile 2",
                              "name": "Work"}])
        first = desktop_launch.open_dashboard(
            opener=self.opener, helper=helper, platform="win32")
        second = desktop_launch.open_dashboard(
            opener=self.opener, helper=helper, platform="win32")
        self.assertTrue(first["opened"])
        self.assertEqual(first["window"], "app")
        self.assertTrue(second["already_open"])
        self.assertEqual(len(self.opened), 1)
        command, kwargs = self.opened[0]
        self.assertEqual(command, ["chrome.exe",
                                   "--profile-directory=Profile 2",
                                   "--app=http://127.0.0.1:8765"])
        # No console flash for the window child; never SW_HIDE.
        self.assertEqual(kwargs.get("creationflags"), 0x08000000)
        self.assertNotIn("startupinfo", kwargs)

    def test_no_chosen_profile_opens_nothing(self):
        helper = FakeHelper([{"directory": "Default", "name": "P"},
                             {"directory": "Profile 1", "name": "W"}])
        result = desktop_launch.open_dashboard(
            opener=self.opener, helper=helper, platform="win32",
            chooser=lambda profiles, platform: None,
            edge_finder=lambda _p: "msedge.exe",
            edge_profiles_fn=lambda system=None: [
                {"directory": "Default", "name": "Edge"}])
        self.assertFalse(result["opened"])
        self.assertEqual(self.opened, [])  # Edge not substituted

    def test_edge_only_when_chrome_absent_single_profile(self):
        helper = FakeHelper([], chrome=None)
        result = desktop_launch.open_dashboard(
            opener=self.opener, helper=helper, platform="win32",
            edge_finder=lambda _p: "msedge.exe",
            edge_profiles_fn=lambda system=None: [
                {"directory": "Default", "name": "Edge"}])
        self.assertTrue(result["opened"])
        self.assertEqual(result["browser"], "Edge")
        self.assertEqual(self.opened[0][0][0], "msedge.exe")
        self.assertIn("--app=http://127.0.0.1:8765",
                      self.opened[0][0])

    def test_edge_several_profiles_fails_closed(self):
        helper = FakeHelper([], chrome=None)
        result = desktop_launch.open_dashboard(
            opener=self.opener, helper=helper, platform="win32",
            edge_finder=lambda _p: "msedge.exe",
            edge_profiles_fn=lambda system=None: [
                {"directory": "Default", "name": "A"},
                {"directory": "Profile 1", "name": "B"}])
        self.assertFalse(result["opened"])
        self.assertEqual(self.opened, [])

    def test_main_prefers_mac_app_and_fallback_guard(self):
        app = Path(self.tmp.name) / "Visaly.app"
        (app / "Contents").mkdir(parents=True)
        (app / "Contents" / "Info.plist").write_text("x", "utf-8")
        result = desktop_launch.main(
            answering=lambda: True, opener=self.opener,
            platform="darwin", app_path=app, environ={},
            log_file=Path(self.tmp.name) / "log")
        self.assertTrue(result["opened"])
        self.assertEqual(result["window"], "mac-app")
        self.assertEqual(self.opened[0][0],
                         ["/usr/bin/open", str(app)])
        # The app's fallback launcher must not re-open the bundle:
        # with the guard set it goes to the profile-checked window.
        self.opened.clear()
        helper = FakeHelper([{"directory": "Default", "name": "P"}])
        result = desktop_launch.main(
            answering=lambda: True, opener=self.opener, helper=helper,
            platform="darwin", app_path=app,
            environ={"VISALY_NO_MAC_APP": "1"},
            log_file=Path(self.tmp.name) / "log")
        self.assertEqual(result["window"], "app")
        self.assertIn("--app=http://127.0.0.1:8765",
                      self.opened[0][0])

    def test_ensure_server_only_opens_nothing(self):
        result = desktop_launch.main(
            answering=lambda: True, opener=self.opener,
            platform="darwin", open_window=False, environ={},
            log_file=Path(self.tmp.name) / "log")
        self.assertFalse(result["opened"])
        self.assertTrue(result["server_ready"])
        self.assertEqual(self.opened, [])

    def test_dynamic_port_url(self):
        self.assertEqual(
            desktop_launch.dashboard_url({"VISALY_PORT": "9999"}),
            "http://127.0.0.1:9999")
        self.assertEqual(
            desktop_launch.dashboard_url({"VISALY_PORT": "junk"}),
            "http://127.0.0.1:8765")


class InstallerWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sh = (ROOT / "install.sh").read_text("utf-8")
        cls.ps1 = (ROOT / "install.ps1").read_text("utf-8")
        cls.docs = (ROOT / "docs" / "DESKTOP-APP.md").read_text("utf-8")

    def test_install_sh_builds_and_prints_visaly_app(self):
        self.assertIn("ja.desktop_app build-mac", self.sh)
        self.assertIn("Applications/Visaly.app", self.sh)
        self.assertIn('open "%s"', self.sh)
        self.assertIn("not a browser tab", self.sh)
        self.assertNotIn("in your browser", self.sh)
        if sys.platform != "win32":  # install.sh runs on Mac; CI Mac checks it
            done = subprocess.run(["bash", "-n", str(ROOT / "install.sh")],
                                  capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
            self.assertEqual(done.returncode, 0, done.stderr)

    def test_install_ps1_icon_and_own_window(self):
        self.assertIn("ja.desktop_app windows-icon", self.ps1)
        self.assertIn("Visaly.ico", self.ps1)
        self.assertIn("$link.IconLocation", self.ps1)
        self.assertIn("PASS: desktop button uses the Visaly icon.",
                      self.ps1)
        self.assertIn("its own window (not a browser tab)", self.ps1)
        self.assertIn(r"scripts\launch_desktop.pyw", self.ps1)

    def test_docs_cover_signing_limits(self):
        for needle in ("ad-hoc", "notarisation", "Gatekeeper",
                       "Developer ID", "fail-closed",
                       "Single-flight", "FALLBACK.txt"):
            self.assertIn(needle, self.docs)


if __name__ == "__main__":
    unittest.main()
