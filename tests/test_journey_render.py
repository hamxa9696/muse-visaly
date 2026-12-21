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
import importlib.util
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

# Framework v5 universal sentinels (bit83): every screen this journey
# screenshots is checked by all eight classes over a live snapshot.
_spec = importlib.util.spec_from_file_location(
    "visaly_sentinels", ROOT / "scripts" / "sentinels.py")
sentinels = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sentinels)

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
        # Server words go to a log, never DEVNULL: a start failure
        # must say why (Windows CI once failed with no output at all).
        self._log = open(Path(self.data) / "server.log", "w",
                         encoding="utf-8", errors="replace")
        self.server = subprocess.Popen(
            [sys.executable, "-m", "ja.web.app"], env=env,
            stdout=self._log, stderr=subprocess.STDOUT)
        for _ in range(120):
            if self.server.poll() is not None:
                break
            try:
                _api("/api/setup")
                break
            except OSError:
                time.sleep(0.5)
        else:
            pass
        try:
            _api("/api/setup")
        except OSError:
            self._log.flush()
            tail = (Path(self.data) / "server.log").read_text(
                "utf-8", "replace")[-2000:]
            self.fail(f"Visaly did not start. Server log:\n{tail}")

    def tearDown(self):
        # Kill the tree: on Windows the UTF-8 rerun is a child, and
        # terminating only the parent leaves the server holding the
        # port for the next test.
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID",
                            str(self.server.pid)],
                           capture_output=True, check=False)
        else:
            self.server.terminate()
        try:
            self.server.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.server.kill()
            self.server.wait(timeout=20)
        self._log.close()

    def assertPlain(self, page, errors=None, screen=""):
        body = page.inner_text("body")
        self.assertNotIn("[object Object]", body)
        self.assertNotIn("TASK_FAILED", body)
        self.assertNotIn("undefined", body.split("Visaly")[0][-200:])
        # All eight sentinel classes over a live page snapshot
        # (controls/timers/layout/lists/perf collected in-page;
        # console + network errors the journey has seen so far).
        findings = sentinels.check_page(page, screen, errors)
        self.assertEqual(
            [], [f"{f['sentinel']}: {f['detail']}" for f in findings],
            f"sentinel findings on screen {screen!r}")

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
            page.on("response", lambda r: errors.append(
                f"HTTP {r.status} {r.url}") if r.status >= 400 else None)
            step_no = [0]
            def shot(name):
                step_no[0] += 1
                page.screenshot(
                    path=str(shots / f"{step_no[0]:02d}-{name}.png"))
                self.assertPlain(page, errors, name)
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
                # Documents first (Bit 63): name/email live on the
                # upload screen, never a separate screen before it.
                page.wait_for_selector("text=Your documents", timeout=10000)
                page.wait_for_selector("text=First, your name and email",
                                       timeout=10000)
                page.get_by_label("Full name, as on your CV").fill("Alex Example")
                page.get_by_label("Email address you apply with").fill(
                    "alex@example.com")
                page.get_by_role(
                    "button", name="Save name and email").click()
                page.wait_for_selector(
                    "text=Write the email address you apply with.",
                    timeout=10000)
                # The 422 above was injected by this test; the
                # console-network sentinel judges real errors only.
                errors[:] = [e for e in errors if "422" not in e
                             and not e.startswith(
                                 "Failed to load resource")]
                shot("plain-error-toast")
                page.unroute("**/api/setup/start")

                # Real save: stays on Documents, upload now enabled.
                page.get_by_role(
                    "button", name="Save name and email").click()
                page.wait_for_selector("text=Your CV", timeout=15000)
                page.wait_for_function(
                    "() => ![...document.querySelectorAll('button')]"
                    ".find(b => b.innerText.includes('Add files to Your CV'))"
                    "?.disabled", timeout=15000)
                shot("documents")

                # Four optional slots, each with its own proof; the
                # summary says what is missing and what it costs, and
                # Continue is available even with nothing uploaded.
                for slot in ("Your CV", "Cover letters", "Certificates",
                             "Other documents"):
                    self.assertTrue(page.get_by_role(
                        "heading", name=slot, exact=True).is_visible(), slot)
                self.assertIn("No CV yet", page.inner_text("body"))
                cont = page.get_by_role(
                    "button", name="Continue to Writer without a CV")
                self.assertTrue(cont.is_enabled())
                # One sticky footer: Back bottom-left, Continue
                # bottom-right, on every Your-details screen.
                geo = page.evaluate("""() => {
                  const footer = document.querySelector('.setup-footer');
                  const btns = [...footer.querySelectorAll('button')]
                    .map(b => { const r = b.getBoundingClientRect();
                      return {t: b.innerText, x: r.x, right: r.right}; });
                  return {btns, right: footer.getBoundingClientRect().right,
                    pos: getComputedStyle(footer).position}; }""")
                self.assertEqual(geo["pos"], "sticky")
                self.assertIn("Back to welcome", geo["btns"][0]["t"])
                self.assertLess(geo["btns"][0]["x"], geo["btns"][-1]["x"])
                self.assertLess(abs(geo["btns"][-1]["right"]
                                    - geo["right"]), 24)
                page.get_by_role(
                    "button", name="Skip Cover letters").click()
                page.wait_for_selector("text=Skipped for now",
                                       timeout=10000)

                # The live failure: only a certificate uploaded. It
                # lands in its own slot with proof, the summary still
                # says the CV is missing, and Continue stays honest.
                cert = Path(self.data) / "course-certificate.txt"
                cert.write_text("Certificate: project delivery course, "
                                "completed with distinction.\n",
                                encoding="utf-8")
                page.get_by_label(
                    "Upload files for Certificates").set_input_files(
                        str(cert))
                page.wait_for_function(
                    "() => document.querySelector("
                    "\"section[aria-label='Certificates']\")"
                    "?.innerText.includes('course-certificate.txt')",
                    timeout=15000)
                cert_slot = page.locator(
                    "section[aria-label='Certificates']").inner_text()
                self.assertIn("course-certificate.txt", cert_slot)
                self.assertIn("1 received", cert_slot)
                self.assertIn("No CV yet", page.inner_text("body"))
                shot("documents-certificate-only")

                # Mixed folder against the CV slot (Bit 62): a CV, a
                # cover letter and a certificate with misleading names
                # are sorted by content into their own slots.
                cv = Path(self.data) / "document1.txt"
                cv.write_text(
                    "Alex Example\nalex@example.com | London\n"
                    "Professional Summary\nDelivery manager.\n"
                    "Work Experience\nSenior Programme Manager, Acme Ltd, "
                    "London\n2021 - Present\n"
                    "- Cut reporting time by 24% by automating reports\n"
                    "Project Manager, Northwind Ltd, Manchester\n"
                    "2018 - 2021\n- Delivered a migration for 400 users\n"
                    "Education\nBSc Computer Science\nCore Skills\nDelivery\n",
                    encoding="utf-8")
                letter = Path(self.data) / "cv-final.txt"
                letter.write_text(
                    "Dear Hiring Manager,\nI am writing to apply for the "
                    "Programme Manager role. I would welcome the "
                    "opportunity to discuss my experience.\n"
                    "Yours sincerely,\nAlex Example\n", encoding="utf-8")
                page.get_by_label(
                    "Upload files for Your CV").set_input_files(
                        [str(cv), str(letter)])
                page.wait_for_selector(
                    "text=Your CV: 1 file received", timeout=15000)
                page.wait_for_selector(
                    "text=Cover letters: 1 file received", timeout=15000)
                body = page.inner_text("body")
                self.assertIn("sorted", body)
                self.assertIn("moved out of Your CV", body)
                self.assertIn("Main CV", body)
                shot("documents-mixed-sorted")
                # Documents -> Writer directly; goals do not block.
                page.get_by_role(
                    "button", name="Continue to Writer").click()
                page.wait_for_selector("text=Your writer", timeout=20000)
                shot("writer-after-documents")
                page.get_by_role(
                    "button", name="5. Goals", exact=True).click()
                page.wait_for_selector("text=Your goals", timeout=20000)
                shot("goals")

                # Goals Continue -> Writer section.
                page.get_by_label("City you live in now").fill("Lahore")
                page.get_by_role("button", name="United Kingdom").click()
                page.get_by_label(
                    "Project delivery and coordination").check()

                # Salary estimate failure: plain words and a retry,
                # never the raw TASK_FAILED code (Bit 59).
                page.route("**/api/fill/salary", lambda route: route.fulfill(
                    status=500, content_type="application/json",
                    body=json.dumps(
                        {"detail": "TASK_FAILED:salary_estimate: boom"})))
                page.get_by_role(
                    "button", name="Estimate from market pay").click()
                page.wait_for_selector(
                    "text=could not estimate market pay", timeout=10000)
                self.assertNotIn("TASK_FAILED", page.inner_text("body"))
                self.assertTrue(page.get_by_role(
                    "button", name="Try the estimate again")
                    .first.is_visible())
                # Injected 500, as above: not a sentinel finding.
                errors[:] = [e for e in errors if "500" not in e
                             and not e.startswith(
                                 "Failed to load resource")]
                shot("salary-plain-error")
                page.unroute("**/api/fill/salary")

                page.get_by_role(
                    "button", name="Continue to What Visaly knows").click()
                page.wait_for_timeout(1000)
                shot("after-goals")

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

                # Profile compile failure: plain recovery with manual
                # role-and-achievement entry and a way back to
                # Documents, never raw TASK_FAILED (Bit 59).
                status = _api("/api/setup")
                status.update({
                    "step": "profile", "done": False, "skipped": False,
                    "draft": None,
                    "build": {"state": "error",
                              "error": "TASK_FAILED:compile_profile: boom"},
                    "steps": {"documents": True, "answers": True,
                              "writer": True, "profile": False,
                              "knowledge": False, "sending": False}})
                page.route("**/api/setup", lambda route: route.fulfill(
                    status=200, content_type="application/json",
                    body=json.dumps(status)))
                page.reload()
                page.wait_for_selector("text=Welcome to Visaly",
                                       timeout=20000)
                page.get_by_role(
                    "button", name="Your details", exact=True).click()
                page.wait_for_selector(
                    "text=Your profile could not be built", timeout=15000)
                self.assertNotIn("TASK_FAILED", page.inner_text("body"))
                # Sticky footer must not cover the manual textarea
                # (Bit 62 screenshot): scroll it into view and prove
                # the boxes do not overlap.
                area = page.locator("textarea").first
                area.scroll_into_view_if_needed()
                page.wait_for_timeout(400)
                boxes = page.evaluate("""() => {
                  const t = document.querySelector('textarea')
                    .getBoundingClientRect();
                  const f = document.querySelector('.setup-footer')
                    .getBoundingClientRect();
                  return {tBottom: t.bottom, fTop: f.top,
                          vh: window.innerHeight}; }""")
                self.assertLessEqual(boxes["tBottom"], boxes["fTop"] + 1)
                shot("profile-error-textarea-clear")
                page.locator("textarea").first.fill(
                    "Delivery manager at a software agency, 2021 to now.\n"
                    "Led a team of six and shipped 30 products.")
                self.assertTrue(page.get_by_role(
                    "button",
                    name="Save these words and build my profile")
                    .is_enabled())
                self.assertTrue(page.get_by_role(
                    "button", name="Try building again").is_visible())
                shot("profile-recovery")
                page.get_by_role(
                    "button", name="Check my documents").click()
                page.wait_for_selector(
                    "h2:text-is(\"Your documents\")", timeout=10000)
                page.wait_for_selector(
                    "text=Your CV: 1 file received", timeout=15000)
                page.unroute("**/api/setup")
                real_errors = [e for e in errors
                               if "favicon" not in e and "422" not in e
                               and "500" not in e
                               # the console twin of the HTTP line below
                               and not e.startswith(
                                   "Failed to load resource")]
                self.assertEqual(real_errors, [])
            finally:
                browser.close()

    def test_profile_timer_advances_with_slow_writer(self):
        """Bit 76 live screenshot: Waiting… 0:00 never moved. Server
        status stays at elapsed 0 (slow writer); the client clock
        must still advance 0:00 -> 0:02 -> 0:05."""
        from playwright.sync_api import sync_playwright

        build = {"state": "running", "error": None, "stage": "writing",
                 "elapsed": 0, "stage_elapsed": 0, "heartbeat_age": 0,
                 "stale": False, "host": "codex", "documents": 3,
                 "attempt": 1}
        with sync_playwright() as play:
            browser = play.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                errors = []
                page.on("console", lambda m: errors.append(m.text)
                        if m.type == "error" else None)
                page.on("pageerror", lambda e: errors.append(str(e)))
                shots = Path(os.environ.get(
                    "JA_JOURNEY_SHOTS", "/tmp/visaly-journey-shots"))
                shots.mkdir(parents=True, exist_ok=True)
                status = _api("/api/setup")
                status.update({
                    "started": True, "step": "profile", "done": False,
                    "skipped": False, "draft": None, "build": build,
                    "steps": {"documents": True, "answers": True,
                              "writer": True, "profile": False,
                              "knowledge": False, "sending": False}})
                page.route("**/api/setup", lambda route: route.fulfill(
                    status=200, content_type="application/json",
                    body=json.dumps(status)))
                page.route("**/api/setup/profile/status",
                           lambda route: route.fulfill(
                               status=200, content_type="application/json",
                               body=json.dumps({"build": build})))
                page.goto(BASE)
                page.wait_for_selector("text=Welcome to Visaly",
                                       timeout=20000)
                page.get_by_role(
                    "button", name="Your details", exact=True).click()
                page.wait_for_selector(
                    "text=Waiting for Codex to analyse 3 documents",
                    timeout=15000)
                page.screenshot(path=str(shots / "profile-timer-0.png"))
                self.assertPlain(page, errors, "profile-timer-0")
                page.wait_for_selector("text=0:02", timeout=6000)
                page.screenshot(path=str(shots / "profile-timer-2.png"))
                self.assertPlain(page, errors, "profile-timer-2")
                page.wait_for_selector("text=0:05", timeout=6000)
                page.screenshot(path=str(shots / "profile-timer-5.png"))
                self.assertPlain(page, errors, "profile-timer-5")
                self.assertTrue(page.get_by_role(
                    "button", name="Cancel building").is_visible())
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
            "paired_at": "2026-12-01T00:00:00Z", "paired_build": "bit63-1",
            "permission_state": None, "system": "mac", "store_url": None,
            "staged_folder": "/tmp/Visaly-extension", "chrome_found": True,
            "honest_limit": "", "folder_ready": True,
            "folder_name": "Visaly-extension", "folder_where": "Downloads",
            "expected_build": "bit63-1", "seen_build": "bit63-1",
            "server_build": "bit63-1", "build_mismatch": False,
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
                self.assertPlain(page, errors, "08-old-hello-code-visible")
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
                self.assertPlain(page, errors, "09-fresh-paired-code-visible")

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
                            port: 8765, build: 'bit63-1',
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
                self.assertPlain(ext_page, errors,
                                 "10-extension-empty-code")
                ext_page.locator("#token").fill(clipped)
                ext_page.locator("#save").click()
                ext_page.wait_for_selector(
                    "text=Code saved. Visaly is answering", timeout=10000)
                ext_page.screenshot(
                    path=str(shots / "11-extension-code-saved.png"))
                self.assertPlain(ext_page, errors,
                                 "11-extension-code-saved")
                self.assertEqual(errors, [])
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
