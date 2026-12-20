"""Bits 29-30: the packaged browser extension for the candidate's own Chrome.

Manifest/permissions audit (no broad standing host permission; employer
sites and tabs stay optional candidate grants), localhost-only relay,
bundle freshness against the helper sources, server acceptance of the
extension home, pairing-code rotation, the Bit 30 robustness harness in
Node (permission state machine granted/partial/declined/revoked, worker
restart/reconnect, injection retry/failure/duplicate guard, server
down/up, token rotation, local-only capped log), and (render gate)
loading the unpacked extension in real Chromium.
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from ja.web import handoff

EXT = Path(__file__).resolve().parent.parent / "extension"


def _stamp_build():
    """The current build stamp, from build.json — never hardcoded here,
    so a bump cannot leave this test asserting yesterday's build."""
    return json.loads((EXT / "build.json").read_text("utf-8"))["build"]


def _build_module():
    spec = importlib.util.spec_from_file_location("ext_build", EXT / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _wait_text(page, selector, needle, timeout=15.0):
    """Poll text: extension-page CSP (script-src 'self') refuses
    Playwright's wait_for_function eval on some Chromium builds."""
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        try:
            last = page.inner_text(selector)
        except Exception:
            last = ""
        if needle in last:
            return last
        page.wait_for_timeout(200)
    raise AssertionError(f"{needle!r} not in {selector}: {last!r}")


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
        for text in (worker, (EXT / "core.js").read_text("utf-8"),
                     (EXT / "popup.js").read_text("utf-8"),
                     (EXT / "options.js").read_text("utf-8")):
            self.assertNotRegex(text, r"https?://(?!127\.0\.0\.1|\*/\*)")
            self.assertNotIn("eval(", text)
            self.assertNotIn("submit()", text)
        # the only import is the bundled shared logic — no remote code
        self.assertEqual(['importScripts("core.js")'],
                         re.findall(r'importScripts\([^)]*\)', worker))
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
            # Canonical LF bytes: a CRLF checkout is the same bundle.
            self.assertEqual(
                hashlib.sha256((EXT / name).read_text("utf-8")
                               .encode("utf-8")).hexdigest(), digest)
        self.assertIn(stamp["build"], (EXT / "service-worker.js").read_text("utf-8"))

    def test_version_stamp_is_the_same_everywhere(self):
        # One build, one stamp: build.json is the source this test
        # derives from, and every other copy must agree with it — the
        # app's expected build, the builder, the worker/popup/options
        # scripts and pages, the manifest version (bit52-1 -> 0.52.1)
        # and the extension README's proof line. A bump that misses a
        # copy fails here instead of on a candidate's computer.
        build = _stamp_build()
        match = re.fullmatch(r"bit(\d+)-(\d+)", build)
        self.assertIsNotNone(match, build)
        self.assertEqual(build, handoff.EXTENSION_BUILD)
        builder = (EXT / "build.py").read_text("utf-8")
        self.assertIn(f'"build": "{build}"', builder)
        for script in ("service-worker.js", "popup.js", "options.js"):
            self.assertIn(f'const BUILD = "{build}";',
                          (EXT / script).read_text("utf-8"), script)
        for page in ("popup.html", "options.html"):
            self.assertIn(f"Build {build} · starting…",
                          (EXT / page).read_text("utf-8"), page)
        self.assertEqual(f"0.{match.group(1)}.{match.group(2)}",
                         self.manifest["version"])
        self.assertIn(f'"Build {build} · buttons ready ✓"',
                      (EXT / "README.md").read_text("utf-8"))

    def test_zip_package_contains_only_the_extension(self):
        build = _build_module()
        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(build, "ROOT", Path(root)):
                for name in ("manifest.json", "service-worker.js", "core.js",
                             "popup.html",
                             "popup.js", "options.html", "options.js",
                             "extension.css", "README.md"):
                    (Path(root) / name).write_text(
                        (EXT / name).read_text("utf-8"), "utf-8")
                out = build.pack()
                first = out.read_bytes()
                names = zipfile.ZipFile(out).namelist()
                # reproducible: packing the same tree again is byte-equal
                self.assertEqual(first, build.pack().read_bytes())
        self.assertIn("manifest.json", names)
        self.assertIn("fill.js", names)
        self.assertIn("core.js", names)
        self.assertIn("icons/icon128.png", names)
        self.assertIn("panel.html", names)
        self.assertNotIn("build.py", names)
        # the store zip carries the extension only: no README, no stamp
        self.assertNotIn("README.md", names)
        self.assertNotIn("build.json", names)
        self.assertEqual(sorted(names), names)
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
                    self.assertTrue(handoff.hello("extension", good, "bit30-1"))
                    self.assertFalse(handoff.hello("extension", "guess", "bit30-1"))
                    forms = handoff.pending("extension", good, "bit30-1")["forms"]
                    self.assertEqual(["APP-abc123"], [f["app"] for f in forms])
                    self.assertIsNone(handoff.pending("extension", "guess", "x"))
                finally:
                    handoff._slots.clear()


    def test_no_broad_standing_host_permission(self):
        # Bit 30 audit: employer-site access must stay an optional,
        # candidate-granted permission — never standing in the manifest.
        m = self.manifest
        self.assertEqual(["http://127.0.0.1/*"], m["host_permissions"])
        self.assertNotIn("https://*/*", m["host_permissions"])
        self.assertNotIn("tabs", m["permissions"])
        self.assertNotIn("alarms", m["permissions"])  # no polling permission
        for forbidden in ("cookies", "webRequest", "history", "downloads",
                          "<all_urls>"):
            self.assertNotIn(forbidden, str(m))

    def test_onboarding_says_grant_is_candidates_and_recommended(self):
        options = (EXT / "options.html").read_text("utf-8")
        popup = (EXT / "popup.html").read_text("utf-8")
        for words in ("Paste the code from the Visaly app here",
                      "The code is in the Visaly app, on the ‘Add Visaly to Chrome’",
                      "Fill this tab", "Turn Allow off",
                      "Allow Visaly on employer sites"):
            self.assertIn(words, options)
        self.assertIn("Allow Visaly on employer sites", popup)
        self.assertIn('id="perm"', popup)       # state visible in popup
        self.assertIn('id="perm-state"', options)  # ... and in options
        for page in ("popup.html", "options.html"):
            self.assertIn('<script src="core.js"></script>',
                          (EXT / page).read_text("utf-8"))

    def test_pairing_checks_before_saving_and_says_the_next_click(self):
        # Bit 35: the old Save wrote whatever was pasted, cleared the box,
        # then showed a tiny generic failure — a wrong code replaced a
        # working one. Now the worker probes for Visaly without the code,
        # sends the code only to Visaly, and saves only after a 200.
        options = (EXT / "options.html").read_text("utf-8")
        options_js = (EXT / "options.js").read_text("utf-8")
        worker = (EXT / "service-worker.js").read_text("utf-8")
        core = (EXT / "core.js").read_text("utf-8")
        self.assertIn('placeholder="Paste the code here"', options)
        self.assertNotIn("Paste the code in the box there", options)
        self.assertIn("Check and save code", options)
        self.assertIn('id="result" class="banner"', options)
        self.assertIn('op: "pair"', options_js)
        self.assertNotIn("storage.local.set", options_js)  # worker saves
        # code cleared only on success, kept on failure for fixing
        self.assertIn('if (result.ok) {\n    $("token").value = "";',
                      options_js)
        self.assertIn('message.op === "pair"', worker)
        self.assertIn("core.cleanCode", worker)
        self.assertIn("core.pairingPorts", worker)  # entered, then 8765/8766
        self.assertLess(worker.index("const probe ="),
                        worker.index("const pair ="))
        self.assertIn("status === 200", worker)
        self.assertIn("cleanCode", core)
        for state in ("checking", "saved", "no-code", "wrong-code",
                      "not-found", "not-visaly"):
            self.assertIn(f'"{state}"', core)

    def test_allow_step_never_dead_ends_when_granted(self):
        # Live screenshot bug: "Done, permission granted" above three
        # grey Allow buttons and a live "Not now", no way forward.
        options = (EXT / "options.html").read_text("utf-8")
        options_js = (EXT / "options.js").read_text("utf-8")
        popup_js = (EXT / "popup.js").read_text("utf-8")
        core = (EXT / "core.js").read_text("utf-8")
        for marker in ('id="allow-choices"', 'id="allow-why"',
                       'id="continue"', 'id="step-done"',
                       'id="done-proof"', 'id="done-close"'):
            self.assertIn(marker, options)
        self.assertIn("permissionUx", core)
        self.assertIn("core.permissionUx", options_js)
        self.assertIn("core.permissionUx", popup_js)
        self.assertIn("showSummary", options_js)   # proof summary
        self.assertIn("autoAdvance", options_js)   # grant moves on itself
        self.assertIn("Allow tab names only", popup_js)  # partial grant
        for state in ("granted", "partial-https", "partial-tabs",
                      "declined", "revoked", "not-asked"):
            self.assertIn(state, core)

    def test_brand_matches_the_app_and_logo_is_the_real_one(self):
        css = (EXT / "extension.css").read_text("utf-8")
        for token in ("Plus Jakarta Sans", "#06283a", "#10b981",
                      "rgb(20 184 166", "#2563eb", "border-radius: 18px",
                      ".banner.success", ".banner.failure",
                      ".banner.checking"):
            self.assertIn(token, css)
        for page in ("options.html", "popup.html"):
            html = (EXT / page).read_text("utf-8")
            self.assertIn('<img src="icons/icon128.png"', html)
            self.assertIn("<h1>Visaly</h1>", html)  # wordmark is the page heading
            self.assertIn('class="banner', html)
        # Icons are web/public/icon-512.png resized by build.py, never a
        # redrawn mark: regenerating from the source reproduces them.
        build = _build_module()
        for size in (16, 32, 48, 128):
            self.assertEqual(build._icon(size),
                             (EXT / "icons" / f"icon{size}.png").read_bytes())
        width, height, _rows = build._decode_png(
            (EXT.parent / "web" / "public" / "icon-512.png").read_bytes())
        self.assertEqual((512, 512), (width, height))

    def test_pairing_code_rotation_kills_the_old_code(self):
        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(handoff.state, "folder",
                                   return_value=Path(root)):
                old = handoff.token()
                self.assertTrue(handoff.hello("extension", old, "bit30-1"))
                new = handoff.rotate_token()
                self.assertNotEqual(old, new)
                self.assertFalse(handoff.hello("extension", old, "bit30-1"))
                self.assertTrue(handoff.hello("extension", new, "bit30-1"))
                self.assertEqual(new, handoff.token())  # kept, not re-rolled

    @unittest.skipUnless(shutil.which("node"), "node not available")
    def test_every_extension_script_parses_and_checks_are_bounded(self):
        # Bit 49 live bug: options.js declared `banner` twice, so Chrome
        # refused the whole script and step 2 stayed on the initial
        # "Checking…" forever. Every shipped script must parse, and the
        # user-visible checks must carry their 3s bounds + retry.
        for script in sorted(EXT.glob("*.js")):
            done = subprocess.run(["node", "--check", str(script)],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=30, check=False)
            self.assertEqual(0, done.returncode,
                             f"{script.name}: {done.stderr}")
        options = (EXT / "options.html").read_text("utf-8")
        options_js = (EXT / "options.js").read_text("utf-8")
        worker = (EXT / "service-worker.js").read_text("utf-8")
        core = (EXT / "core.js").read_text("utf-8")
        self.assertIn('id="perm-retry"', options)
        self.assertIn("Check Allow again", options)
        self.assertIn("CHECK_TIMEOUT_MS = 3000", core)
        self.assertIn('"unknown"', core)
        self.assertIn("directPermission", options_js)
        self.assertIn("containsPermission", options_js)
        self.assertIn("containsPermission", worker)
        self.assertIn("storageGet", worker)
        self.assertIn("checkDiagnostic", core)

    @unittest.skipUnless(shutil.which("node"), "node not available")
    def test_robustness_harness(self):
        harness = Path(__file__).resolve().parent / "extension_harness.js"
        done = subprocess.run(
            ["node", str(harness), str(EXT)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, check=False)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        verdicts = json.loads(done.stdout)
        self.assertGreaterEqual(len(verdicts), 35)
        self.assertTrue(all(v == "pass" for v in verdicts.values()), verdicts)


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
                _wait_text(page, "#status", "Your code is not in yet", 10)
                # Script-alive proof: build + buttons ready, prominent.
                self.assertIn(f"Build {_stamp_build()} · buttons ready ✓",
                              page.inner_text("#build"))
                # permission state is visible in the popup, grant offered
                _wait_text(page, "#perm", "Allow is not on yet", 10)
                self.assertTrue(page.is_visible("#grant"))
                page.goto(f"chrome-extension://{ext_id}/options.html")
                body = page.inner_text("body")
                self.assertIn("Paste the code from the Visaly app here", body)
                self.assertIn("The code is in the Visaly app", body)
                _wait_text(page, "#perm-state", "Allow is not on yet", 10)
                self.assertIn(f"Build {_stamp_build()} · buttons ready ✓",
                              page.inner_text("#build"))
                # Buttons actually work (the live dead-button bug):
                # Not now -> Continue appears; Check Allow again resolves.
                page.click("#decline")
                page.wait_for_selector("#continue", state="visible",
                                       timeout=10000)
                # Unpaired: Continue sends the person to the code box.
                page.click("#continue")
                page.wait_for_selector("#token", state="visible",
                                       timeout=10000)
                # Save with no code: a clear failure banner, not silence.
                page.click("#save")
                page.wait_for_selector("#result", state="visible",
                                       timeout=10000)
                page.click("#show-log")
                page.wait_for_selector("#log", state="visible",
                                       timeout=10000)
                page.goto(f"chrome-extension://{ext_id}/panel.html")
                # Panel CSP refuses Playwright eval; poll the text.
                for _ in range(50):
                    if "buttons ready" in page.inner_text("#link"):
                        break
                    page.wait_for_timeout(200)
                self.assertIn("buttons ready", page.inner_text("#link"))
            finally:
                context.close()
