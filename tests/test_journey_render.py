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
                code = ext.get("pairing_code") or ext.get("code")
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


if __name__ == "__main__":
    unittest.main()
