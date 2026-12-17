"""Bit 29: the packaged browser extension for the candidate's own Chrome.

Manifest/permissions audit, localhost-only relay, bundle freshness against
the helper sources, server acceptance of the extension home, and (render
gate) loading the unpacked extension in real Chromium.
"""
import hashlib
import importlib.util
import json
import os
import re
import struct
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from ja.web import handoff

EXT = Path(__file__).resolve().parent.parent / "extension"


def _build_module():
    spec = importlib.util.spec_from_file_location("ext_build", EXT / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ExtensionTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((EXT / "manifest.json").read_text("utf-8"))

    def test_manifest_is_mv3_minimal_and_complete(self):
        m = self.manifest
        self.assertEqual(3, m["manifest_version"])
        self.assertEqual({"activeTab", "scripting", "storage", "sidePanel"},
                         set(m["permissions"]))
        self.assertEqual(["tabs"], m["optional_permissions"])
        self.assertEqual(["http://127.0.0.1/*"], m["host_permissions"])
        self.assertEqual({"https://*/*", "http://*/*"},
                         set(m["optional_host_permissions"]))
        self.assertNotIn("content_scripts", m)  # no standing page access
        self.assertEqual("service-worker.js", m["background"]["service_worker"])
        self.assertEqual("popup.html", m["action"]["default_popup"])
        self.assertEqual("options.html", m["options_page"])
        self.assertEqual("panel.html", m["side_panel"]["default_path"])
        csp = m["content_security_policy"]["extension_pages"]
        self.assertIn("script-src 'self'", csp)
        self.assertIn("object-src 'self'", csp)
        for size in (16, 32, 48, 128):
            icon = EXT / "icons" / f"icon{size}.png"
            data = icon.read_bytes()
            self.assertEqual(b"\x89PNG\r\n\x1a\n", data[:8])
            self.assertEqual((size, size), struct.unpack(">II", data[16:24]))

    def test_relay_is_localhost_only_allowlisted_and_loads_no_remote_code(self):
        worker = (EXT / "service-worker.js").read_text("utf-8")
        self.assertIn('"http://127.0.0.1:" + port + "/api/filler"', worker)
        for text in (worker, (EXT / "popup.js").read_text("utf-8"),
                     (EXT / "options.js").read_text("utf-8")):
            self.assertNotRegex(text, r"https?://(?!127\.0\.0\.1|\*/\*)")
            self.assertNotIn("eval(", text)
            self.assertNotIn("importScripts", text)
            self.assertNotIn("submit()", text)
        # the same allowlist the generated loader uses (Bit 27)
        for word in ("pending", "panel", "done", "hello", "sent", "typed",
                     "seen", "trace", "session", "answer", "guide", "choose",
                     "operate", "operated", "open", "decline"):
            self.assertIn(word, worker)
        self.assertIn("sender.id === chrome.runtime.id", worker)
        self.assertIn("home=extension", worker)

    def test_bundle_is_fresh_against_helper_sources(self):
        build = _build_module()
        for name, text in build.generated().items():
            self.assertEqual(text, (EXT / name).read_text("utf-8"),
                             f"{name} stale: run python3 extension/build.py")
        stamp = json.loads((EXT / "build.json").read_text("utf-8"))
        for name, digest in stamp["sources"].items():
            self.assertEqual(
                hashlib.sha256((EXT / name).read_bytes()).hexdigest(), digest)
        self.assertIn(stamp["build"], (EXT / "service-worker.js").read_text("utf-8"))

    def test_zip_package_contains_only_the_extension(self):
        build = _build_module()
        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(build, "ROOT", Path(root)):
                for name in ("manifest.json", "service-worker.js", "popup.html",
                             "popup.js", "options.html", "options.js",
                             "extension.css", "README.md"):
                    (Path(root) / name).write_text(
                        (EXT / name).read_text("utf-8"), "utf-8")
                out = build.pack()
                names = zipfile.ZipFile(out).namelist()
        self.assertIn("manifest.json", names)
        self.assertIn("fill.js", names)
        self.assertNotIn("build.py", names)
        self.assertTrue(all(not n.startswith("/") and ".." not in n for n in names))

    def test_server_accepts_the_extension_home_with_the_pairing_token(self):
        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(handoff.state, "folder",
                                   return_value=Path(root)):
                good = handoff.token()
                handoff._slots["APP-abc123"] = {
                    "data": {"app": "APP-abc123",
                             "url": "https://jobs.example.com/apply"},
                    "at": time.time(), "result": None, "home": "window"}
                try:
                    self.assertTrue(handoff.hello("extension", good, "bit29-1"))
                    self.assertFalse(handoff.hello("extension", "guess", "bit29-1"))
                    forms = handoff.pending("extension", good, "bit29-1")["forms"]
                    self.assertEqual(["APP-abc123"], [f["app"] for f in forms])
                    self.assertIsNone(handoff.pending("extension", "guess", "x"))
                finally:
                    handoff._slots.clear()


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"),
                     "Set JA_TEST_RENDER for browser tests")
class ExtensionBrowserTests(unittest.TestCase):
    def test_unpacked_extension_loads_and_popup_reports_unpaired(self):
        from playwright.sync_api import sync_playwright

        with tempfile.TemporaryDirectory() as root, sync_playwright() as play:
            context = play.chromium.launch_persistent_context(
                str(Path(root) / "profile"),
                executable_path=str(handoff.browser_binary()),
                headless=False,
                args=["--headless=new", f"--disable-extensions-except={EXT}",
                      f"--load-extension={EXT}"])
            try:
                worker = (context.service_workers[0] if context.service_workers
                          else context.wait_for_event("serviceworker", timeout=15000))
                ext_id = worker.url.split("/")[2]
                page = context.new_page()
                page.goto(f"chrome-extension://{ext_id}/popup.html")
                page.wait_for_function(
                    "document.getElementById('status').textContent.includes('Not paired')",
                    timeout=10000)
                self.assertIn("bit29", page.inner_text("#build"))
                page.goto(f"chrome-extension://{ext_id}/options.html")
                self.assertIn("127.0.0.1", page.inner_text("body"))
            finally:
                context.close()
