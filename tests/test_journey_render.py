"""True end-to-end first-run journey in real Chromium (Bit 57).

Why this exists: two extreme regressions passed every unit/harness
gate while the live journey still broke — a red guard toast on the
extension guide, setup saying steps were locked while Your details
was open, and Continue on name/email toasting "[object Object]".
Unit tests never walked the journey a person walks. This does:
fresh data folder, real server, real Chromium, mocked extension
hello, details Continue through the sections, and error injection
asserting plain words — never "[object Object]" — on screen.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT = 8871
BASE = f"http://127.0.0.1:{PORT}"
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _api(path, body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        BASE + path, data=data, method="GET" if body is None else "POST",
        headers={"x-visaly-app": "1", "content-type": "application/json",
                 **(headers or {})})
    with _OPENER.open(req, timeout=15) as reply:
        return json.loads(reply.read().decode("utf-8"))


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"),
                     "Set JA_TEST_RENDER for browser tests")
class FreshJourneyTests(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp(prefix="visaly-journey-")
        env = {**os.environ, "JA_DATA_HOME": self.data,
               "VISALY_PORT": str(PORT), "JA_NO_NOTIFY": "1",
               "PYTHONPATH": str(ROOT / "src"),
               "NO_PROXY": "127.0.0.1,localhost",
               "no_proxy": "127.0.0.1,localhost"}
        self.server = subprocess.Popen(
            [sys.executable, "-m", "ja.web.app"], env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            try:
                _api("/api/setup")
                break
            except OSError:
                time.sleep(0.5)
        else:
            self.fail("Visaly did not start")

    def tearDown(self):
        self.server.terminate()
        self.server.wait(timeout=20)

    def assertPlain(self, page):
        body = page.inner_text("body")
        self.assertNotIn("[object Object]", body)
        self.assertNotIn("undefined", body.split("Visaly")[0][-200:])

    def test_fresh_journey_details_continue_and_plain_errors(self):
        from playwright.sync_api import sync_playwright

        with sync_playwright() as play:
            browser = play.chromium.launch(headless=True)
            page = browser.new_page()
            shots = Path(os.environ.get(
                "JA_JOURNEY_SHOTS", "/tmp/visaly-journey-shots"))
            shots.mkdir(parents=True, exist_ok=True)
            errors = []
            page.on("console", lambda m: errors.append(m.text)
                    if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            step_no = [0]
            def shot(name):
                step_no[0] += 1
                page.screenshot(
                    path=str(shots / f"{step_no[0]:02d}-{name}.png"))
                self.assertPlain(page)
            try:
                page.goto(BASE + "/")
                page.wait_for_selector("text=Welcome to Visaly",
                                       timeout=20000)
                shot("welcome")

                # Error injection first: a 422-shaped detail list must
                # reach the person as plain words, never [object Object].
                page.route("**/api/setup/start", lambda route: route.fulfill(
                    status=422, content_type="application/json",
                    body=json.dumps({"detail": [
                        {"loc": ["body", "email"],
                         "msg": "Write the email address you apply with.",
                         "type": "value_error"}]})))
                page.get_by_role("button", name="Your details", exact=True).click()
                page.wait_for_selector("text=Who are you?", timeout=10000)
                page.get_by_label("Full name, as on your CV").fill("Alex Example")
                page.get_by_label("Email address you apply with").fill(
                    "alex@example.com")
                page.get_by_role("button", name="Continue", exact=True).click()
                page.wait_for_selector(
                    "text=Write the email address you apply with.",
                    timeout=10000)
                shot("plain-error-toast")
                page.unroute("**/api/setup/start")

                # Real Continue: name/email saves and moves to Documents.
                page.get_by_role("button", name="Continue", exact=True).click()
                page.wait_for_selector("text=Your documents", timeout=15000)
                shot("documents")

                # Upload a CV and continue to Goals.
                cv = Path(self.data) / "cv.txt"
                cv.write_text("Alex Example\nDelivery manager, 6 years.\n",
                              encoding="utf-8")
                page.locator("input[type=file]").first.set_input_files(str(cv))
                page.wait_for_selector("text=cv.txt", timeout=15000)
                page.get_by_role("button", name="Continue", exact=True).click()
                page.wait_for_selector("text=Your goals", timeout=20000)
                shot("goals")

                # Goals Continue -> Writer section.
                page.get_by_label("City you live in now").fill("Lahore")
                page.get_by_role("button", name="United Kingdom").click()
                page.get_by_label(
                    "Project delivery and coordination").check()
                page.get_by_role("button", name="Continue", exact=True).last.click()
                page.wait_for_selector("text=Writer", timeout=20000)
                shot("writer")

                # Mocked extension hello: pairing code from the app,
                # hello as the extension would send it.
                ext = _api("/api/setup/extension")
                code = (ext.get("pairing") or {}).get("code")
                if code:
                    hello = _api("/api/filler/hello",
                                 {"build": ext.get("server_build"),
                                  "permission": "granted"},
                                 headers={"x-visaly": code})
                    self.assertTrue(hello.get("ok", True))

                # Gating words must not contradict an open details flow.
                body = page.inner_text("body")
                if "locked until" in body:
                    self.assertIn("Your details", body)
                    self.assertNotIn(
                        "locked until it is done — finish it first, "
                        "then they open", body)
                shot("after-hello")
                page.get_by_role("button", name="Summary", exact=True).click()
                page.wait_for_timeout(800)
                shot("summary")
                real_errors = [e for e in errors
                               if "favicon" not in e and "422" not in e]
                self.assertEqual(real_errors, [])
            finally:
                browser.close()

    def test_pairing_code_old_hello_empty_extension_and_copy(self):
        """Exact live screenshots: guide paired-before, extension empty.

        Code must stay visible/copyable, clipboard read-back must
        equal it (asserted by length/hash, never printed), and the
        extension empty state must name the next click then accept
        the pasted code.
        """
        import hashlib
        from playwright.sync_api import sync_playwright

        test_code = "test-code-58-not-a-secret"
        status = {
            "installed": True, "installed_in_chosen": True,
            "profiles": ["Profile 2"],
            "chrome_profiles": [{"directory": "Profile 2", "name": "You"}],
            "chosen_profile": {"directory": "Profile 2", "name": "You"},
            "needs_profile_choice": False, "developer_mode": True,
            "paired": False, "paired_ever": True, "paired_fresh": False,
            "paired_at": "2026-12-01T00:00:00Z", "paired_build": "bit58-1",
            "permission_state": None, "system": "mac", "store_url": None,
            "staged_folder": "/tmp/Visaly-extension", "chrome_found": True,
            "honest_limit": "", "folder_ready": True,
            "folder_name": "Visaly-extension", "folder_where": "Downloads",
            "expected_build": "bit58-1", "seen_build": "bit58-1",
            "server_build": "bit58-1", "build_mismatch": False,
            "repair_needed": False, "staged_builds": [],
            "guide": {"current": "pair", "complete": False, "steps": []},
            "pairing": {"port": PORT, "code": test_code},
            "readiness": {"state": "needs-pair", "ready": False,
                          "forward": True, "warning": False,
                          "next_action": "Paste the code in the extension"},
        }
        shots = Path(os.environ.get(
            "JA_JOURNEY_SHOTS", "/tmp/visaly-journey-shots"))
        shots.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as play:
            browser = play.chromium.launch(headless=True)
            context = browser.new_context()
            context.grant_permissions(
                ["clipboard-read", "clipboard-write"], origin=BASE)
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            try:
                page.route("**/api/setup/extension", lambda route: route.fulfill(
                    status=200, content_type="application/json",
                    body=json.dumps(status)))
                page.goto(BASE + "/")
                page.wait_for_selector("text=Welcome to Visaly", timeout=20000)
                page.get_by_role(
                    "button", name="Or jump to: Add Visaly to Chrome").click()
                page.wait_for_selector(
                    "text=Your code worked before", timeout=15000)
                self.assertTrue(page.locator("[data-pairing-code]").is_visible())
                page.screenshot(path=str(shots / "08-old-hello-code-visible.png"))
                page.get_by_role("button", name="Copy the code").click()
                page.wait_for_selector(
                    "text=Code copied and checked", timeout=10000)
                clipped = page.evaluate("navigator.clipboard.readText()")
                self.assertEqual(len(clipped), len(test_code))
                self.assertEqual(
                    hashlib.sha256(clipped.encode()).hexdigest(),
                    hashlib.sha256(test_code.encode()).hexdigest())

                # Returning fresh-paired: code still visible/copyable.
                status.update({"paired": True, "paired_fresh": True,
                               "permission_state": "granted",
                               "readiness": {"state": "ready", "ready": True,
                                             "forward": True,
                                             "warning": False,
                                             "next_action": "Continue"}})
                page.reload()
                page.wait_for_selector("text=Welcome to Visaly", timeout=20000)
                page.get_by_role(
                    "button", name="Or jump to: Add Visaly to Chrome").click()
                page.wait_for_selector("[data-pairing-code]", timeout=15000)
                page.screenshot(path=str(shots / "09-fresh-paired-code-visible.png"))

                # Extension storage cleared: empty state + paste success.
                ext_page = context.new_page()
                ext_page.add_init_script("""
                  window.__paired = false;
                  window.chrome = {
                    runtime: {lastError: null, sendMessage: (msg, cb) => {
                      if (msg.op === 'pair') {
                        window.__paired = msg.code === 'test-code-58-not-a-secret';
                        cb(window.__paired
                          ? {ok:true, tone:'success', title:'✓ Code saved. Visaly is answering.', detail:'Checked.', next:'Next click: Allow below.', port:8765}
                          : {ok:false, tone:'failure', title:'That code did not work.', detail:'', next:'Copy again.'});
                      } else {
                        cb({paired: window.__paired, reachable: window.__paired,
                            port: 8765, build: 'bit58-1',
                            serverLabel: window.__paired ? 'Visaly is answering.' : 'No code saved yet.',
                            permission: {state:'not-asked', https:false, tabs:false,
                              canAutoFill:false, label:'Allow is not on yet.', detail:''},
                            lastInjectFailure: null});
                      }
                    }},
                    storage: {local: {get: async () => ({})}},
                    permissions: {
                      contains: (want, cb) => cb(false),
                      request: async () => false,
                      onAdded: {addListener: () => {}},
                      onRemoved: {addListener: () => {}}},
                  };
                """)
                ext_page.goto((ROOT / "extension" / "options.html").as_uri())
                ext_page.wait_for_selector(
                    "text=No code saved in this extension yet", timeout=10000)
                ext_page.screenshot(
                    path=str(shots / "10-extension-empty-code.png"))
                ext_page.locator("#token").fill(clipped)
                ext_page.locator("#save").click()
                ext_page.wait_for_selector(
                    "text=Code saved. Visaly is answering", timeout=10000)
                ext_page.screenshot(
                    path=str(shots / "11-extension-code-saved.png"))
                self.assertEqual(errors, [])
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
