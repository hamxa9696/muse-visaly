"""Bit 60: app + unpacked extension end-to-end in real Chromium.

The journey a person walks: fresh Visaly, dummy CV/goals, fixture job
discovery, copy the pairing code from the app, paste it in the real
extension options page, Allow (Chrome's own prompt cannot be clicked
headless, so the grant is seeded in the test profile exactly as Chrome
records it, then the same profile relaunches), popup/panel, then a
waiting application form filled by the extension — declaration left
untouched, Submit never pressed, trust check ready.
"""
import base64
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "extension"
PORT = 8878
BASE = f"http://127.0.0.1:{PORT}"
FORM = "https://acme.example/apply"
HTML = """<!doctype html><title>Acme application</title><h1>Apply at Acme</h1>
<form id=f><label>First name <input name=first></label>
<label>Email <input type=email name=email></label>
<label>Do you require visa sponsorship? <select name=sponsor>
<option></option><option>Yes</option><option>No</option></select></label>
<label><input type=checkbox name=declare> I declare this is true</label>
<button type=submit>Submit application</button></form>
<script>window.submitted=false;f.onsubmit=e=>{e.preventDefault();
window.submitted=true}</script>"""
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _api(path, body=None):
    req = urllib.request.Request(
        BASE + path, data=None if body is None else json.dumps(body).encode(),
        method="GET" if body is None else "POST",
        headers={"x-visaly-app": "1", "content-type": "application/json"})
    with _OPENER.open(req, timeout=15) as reply:
        return json.loads(reply.read().decode("utf-8"))


def _wait_text(page, selector, needle, timeout=20.0):
    """Poll text: extension-page CSP refuses wait_for_function eval
    on some Chromium builds (Windows CI)."""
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


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"),
                     "Set JA_TEST_RENDER for browser tests")
class ExtensionJourneyTests(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="visaly-ext-journey-"))
        (self.data / "bin").mkdir()
        sys.path.insert(0, str(ROOT / "src"))
        from ja.web import handoff
        self.binary = str(handoff.browser_binary())
        link_name = ("google-chrome.exe" if sys.platform == "win32"
                     else "google-chrome")
        (self.data / "bin" / link_name).symlink_to(self.binary)
        env = {**os.environ, "JA_DATA_HOME": str(self.data),
               "VISALY_PORT": str(PORT), "JA_NO_NOTIFY": "1",
               "PYTHONPATH": str(ROOT / "src"), "HOME": str(self.data),
               "USERPROFILE": str(self.data),
               "PATH": str(self.data / "bin") + os.pathsep
               + os.environ["PATH"],
               "NO_PROXY": "127.0.0.1,localhost",
               "no_proxy": "127.0.0.1,localhost"}
        os.environ["JA_DATA_HOME"] = str(self.data)
        self._log = open(self.data / "server.log", "w",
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
        try:
            _api("/api/setup")
        except OSError:
            self._log.flush()
            tail = (self.data / "server.log").read_text(
                "utf-8", "replace")[-2000:]
            self.fail(f"Visaly did not start. Server log:\n{tail}")
        self._seed()

    def tearDown(self):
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

    def _seed(self):
        _api("/api/setup/start",
             {"name": "Alex Example", "email": "alex@example.com"})
        self.db = next(self.data.rglob("profile.db"))
        cand = self.db.parent
        self.cand = cand
        cv = ("Alex Example\nAnalyst, Acme Consulting 2021-2026\n"
              "Achievement: cut reporting time 40% with Python.\n")
        _api("/api/documents", {
            "name": "Alex Example CV.txt", "folder": "CV",
            "data": base64.b64encode(cv.encode()).decode()})
        _api("/api/setup/answers", {
            "city": "London", "languages": [{"code": "en", "level": "C1"}],
            "target_countries": ["GB"],
            "role_families": ["project_delivery"],
            "needs_sponsorship": True, "notice_period": "1 month",
            "salary_floor": {"GBP": 55000}})
        app_id = "APP-abcdef123456"
        self.app_id = app_id
        job = {"title": "Business Analyst", "company": "Acme",
               "apply_url": FORM}
        con = sqlite3.connect(self.db)
        con.execute("INSERT OR IGNORE INTO profile_revisions"
                    "(digest,profile_json) VALUES('p','{}')")
        con.execute("INSERT INTO jobs(id,source,external_id,content_hash,"
                    "job_json) VALUES(?,?,?,?,?)",
                    (app_id, "test", app_id, app_id, json.dumps(job)))
        con.execute("INSERT INTO applications(id,job_id,profile_digest,"
                    "state,model_json) VALUES(?,?,'p','docs_ready','{}')",
                    (app_id, app_id))
        con.execute(
            "INSERT INTO fill_sessions(app_id,state,url,host,answers_json,"
            "created_at,updated_at,expires_at) VALUES(?,?,?,?,?,?,?,?)",
            (app_id, "waiting-user", FORM, "acme.example",
             json.dumps({"First name": "Alex", "Email": "alex@example.com",
                         "Do you require visa sponsorship?": "Yes"}),
             "2026-12-18T00:00:00Z", "2026-12-18T00:00:00Z",
             "2027-12-18T00:00:00Z"))
        con.commit()
        con.close()
        docs = cand / "applications" / app_id
        docs.mkdir(parents=True)
        for name in ("cv.pdf", "cv.docx", "letter.pdf", "letter.docx"):
            (docs / name).write_bytes(b"%PDF-1.4 test")
        (docs / "answers.json").write_text(json.dumps({
            "form_url": FORM,
            "answers": {"First name": "Alex", "Email": "alex@example.com",
                        "Do you require visa sponsorship?": "Yes"}}))
        from ja import discovery
        from ja.db import transaction
        seed = discovery.read_seed(
            {"adapter": "ashby", "board": "acme", "company": "Acme"})
        rows = [
            {"title": "Business Analyst", "location": "London",
             "jobUrl": FORM,
             "descriptionPlain": "We offer visa sponsorship. Python, SQL."},
            {"title": "Operations Analyst", "location": "Dublin",
             "jobUrl": "https://acme.example/jobs/ops",
             "descriptionPlain": "No visa sponsorship."}]
        items = [discovery.normalize(seed, r) for r in rows]
        with transaction(cand) as db:
            discovery.persist(
                db, [(seed, {"vacancies": items, "complete": True,
                             "etag": None})])

    def test_pair_allow_fill_trust(self):
        from playwright.sync_api import sync_playwright

        jobs = _api("/api/jobs")
        self.assertEqual(1, jobs["total"])  # no-sponsorship job excluded
        self.assertEqual("A", jobs["jobs"][0]["sponsorship"])
        _api(f"/api/jobs/{jobs['jobs'][0]['id']}/mark", {"state": "saved"})

        shots = Path(os.environ.get("JA_JOURNEY_SHOTS",
                                    "/tmp/visaly-ext-journey-shots"))
        shots.mkdir(parents=True, exist_ok=True)
        errors = []

        def watch(page):
            page.on("console", lambda m: errors.append(m.text)
                    if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))

        with sync_playwright() as play:
            def launch():
                ctx = play.chromium.launch_persistent_context(
                    str(self.data / "profile"), executable_path=self.binary,
                    headless=False, viewport={"width": 1280, "height": 800},
                    record_video_dir=str(shots / "video"),
                    args=["--headless=new",
                          f"--disable-extensions-except={EXT}",
                          f"--load-extension={EXT}"])
                ctx.grant_permissions(
                    ["clipboard-read", "clipboard-write"], origin=BASE)
                return ctx

            ctx = launch()
            worker = (ctx.service_workers[0] if ctx.service_workers else
                      ctx.wait_for_event("serviceworker", timeout=15000))
            ext = worker.url.split("/")[2]
            app = ctx.new_page()
            watch(app)
            app.goto(BASE + "/")
            app.wait_for_selector("text=Welcome to Visaly", timeout=20000)
            app.wait_for_timeout(2000)
            app.screenshot(path=str(shots / "01-welcome.png"))
            jump = app.get_by_role(
                "button", name="Or jump to: Add Visaly to Chrome")
            if jump.count():
                jump.click()
                app.wait_for_timeout(2500)
            app.screenshot(path=str(shots / "02-guide.png"), full_page=True)
            for name in ("Get the folder ready", "Make the folder again"):
                button = app.get_by_role("button", name=name)
                if button.count() and button.first.is_visible():
                    button.first.click()
                    app.wait_for_timeout(2000)
                    break
            code_el = app.locator("[data-pairing-code]")
            if not code_el.count():
                show = app.get_by_role("button", name="Show my code")
                if show.count():
                    show.first.click()
                    app.wait_for_timeout(1500)
            self.assertTrue(code_el.count(), "pairing code visible in app")
            app.get_by_role("button", name="Copy the code").first.click()
            app.wait_for_timeout(800)
            code = app.evaluate("navigator.clipboard.readText()").strip()
            self.assertGreater(len(code), 10)
            self.assertIn("Code copied and checked", app.inner_text("body"))
            app.screenshot(path=str(shots / "03-code-copy.png"),
                           full_page=True)

            opt = ctx.new_page()
            watch(opt)
            opt.goto(f"chrome-extension://{ext}/options.html")
            opt.wait_for_timeout(1500)
            self.assertIn("buttons ready", opt.inner_text("#build"))
            opt.click("#advanced-port summary")
            opt.fill("#port", str(PORT))
            opt.fill("#token", code)
            opt.click("#save")
            opt.wait_for_selector("#result:not([hidden])", timeout=15000)
            self.assertIn("Code saved", opt.inner_text("#result"))
            opt.screenshot(path=str(shots / "04-paired.png"), full_page=True)
            opt.click("#grant-recommended")
            opt.wait_for_timeout(3000)
            opt.screenshot(path=str(shots / "05-allow-asking.png"),
                           full_page=True)
            # Close pages first: a pending Allow prompt can keep the
            # browser (and its profile lock) alive past ctx.close()
            # on CI, and the seeded grant then gets overwritten by
            # the still-running browser's exit flush.
            for page in list(ctx.pages):
                try:
                    page.close()
                except Exception:
                    pass
            ctx.close()

            # Chrome's own Allow prompt is browser UI: seed the grant as
            # Chrome records it, relaunch the same profile. On CI the
            # first seed was sometimes ignored (the browser had not
            # finished letting go of the profile, and its exit flush
            # overwrote the seed), so seed -> relaunch -> prove with
            # getAll, retrying the whole cycle, never assuming.
            granted = {
                "api": ["tabs", "activeTab", "scripting", "storage",
                        "sidePanel"],
                "explicit_host": ["https://*/*", "http://*/*",
                                  "http://127.0.0.1/*"],
                "manifest_permissions": [], "scriptable_host": []}

            def seed_grant():
                # Wait for Chrome to release the profile lock.
                for lock in (self.data / "profile" / "lockfile",
                             self.data / "profile" / "SingletonLock"):
                    for _ in range(100):
                        if not lock.exists() and not lock.is_symlink():
                            break
                        time.sleep(0.2)
                for name in ("Preferences", "Secure Preferences"):
                    pref = self.data / "profile" / "Default" / name
                    if not pref.is_file():
                        print(f"[seed-grant] {name}: missing", flush=True)
                        continue
                    prefs = json.loads(pref.read_text("utf-8"))
                    records = (prefs.setdefault("extensions", {})
                               .setdefault("settings", {}))
                    print(f"[seed-grant] {name} records=" + repr({
                        k: (v.get("path"), v.get("active_permissions"))
                        for k, v in records.items()}), flush=True)
                    # Seed our extension's record wherever Chrome put
                    # it: by id, or by its folder path (on CI the id
                    # entry in Preferences was an empty shell with no
                    # path, and Chrome ignored it).
                    targets = [records.setdefault(ext, {})]
                    for key, record in records.items():
                        path = str(record.get("path") or "")
                        if key != ext and path.replace("\\", "/") \
                                .rstrip("/").endswith("/extension"):
                            targets.append(record)
                    for settings in targets:
                        for key in ("active_permissions",
                                    "granted_permissions",
                                    "runtime_granted_permissions"):
                            settings[key] = json.loads(
                                json.dumps(granted))
                        # Newer Chrome withholds host access until the
                        # person turns it on per site; a seeded grant
                        # must clear that too, or contains says no.
                        settings["withholding_permissions"] = False
                        settings["withheld_permissions"] = {
                            "api": [], "explicit_host": [],
                            "manifest_permissions": [],
                            "scriptable_host": []}
                    pref.write_text(json.dumps(prefs), "utf-8")

            ctx = None
            seen = {}
            for _attempt in range(3):
                seed_grant()
                ctx = launch()
                worker = (ctx.service_workers[0] if ctx.service_workers
                          else ctx.wait_for_event("serviceworker",
                                                  timeout=15000))
                seen = worker.evaluate(
                    "async () => await chrome.permissions.getAll()")
                pref = self.data / "profile" / "Default" / "Preferences"
                try:
                    saved = json.loads(pref.read_text("utf-8"))
                    record = (saved.get("extensions", {})
                              .get("settings", {}).get(ext, {}))
                    print(f"[seed-grant] ext={ext} getAll={seen} "
                          f"prefs_active={record.get('active_permissions')} "
                          f"prefs_path={record.get('path')}", flush=True)
                except Exception as exc:
                    print(f"[seed-grant] prefs unreadable: {exc}",
                          flush=True)
                if ("https://*/*" in seen.get("origins", [])
                        and "tabs" in seen.get("permissions", [])):
                    break
                ctx.close()
                ctx = None
            self.assertIsNotNone(
                ctx, f"seeded Allow grant never took: getAll={seen}")
            try:
                opt = ctx.new_page()
                watch(opt)
                try:
                    opt.goto(f"chrome-extension://{ext}/options.html")
                except Exception as exc:
                    # The options page can reload itself on relaunch,
                    # interrupting our navigation to the same URL
                    # (seen on macOS CI). We are already heading to
                    # the right page; wait and continue.
                    if "interrupted by another navigation" not in str(exc):
                        raise
                    opt.wait_for_load_state("load", timeout=15000)
                _wait_text(opt, "#perm-state", "Allow is on", 20)
                if opt.locator("#continue").is_visible():
                    opt.click("#continue")
                    opt.wait_for_timeout(1000)
                self.assertTrue(opt.locator("#step-done").is_visible())
                opt.screenshot(path=str(shots / "06-allow-done.png"),
                               full_page=True)
                # Bit 63: extension Done -> Documents directly, no
                # details/write-yourself screens in between.
                app = ctx.new_page()
                watch(app)
                app.goto(BASE + "/")
                app.wait_for_selector("text=Welcome to Visaly",
                                      timeout=20000)
                app.wait_for_timeout(2500)
                jump = app.get_by_role(
                    "button", name="Or jump to: Add Visaly to Chrome")
                if jump.count() and jump.first.is_visible():
                    jump.first.click()
                    app.wait_for_timeout(2500)
                app.get_by_role(
                    "button", name="Add your CV and documents").first.click()
                app.wait_for_selector("h2:text-is(\"Your documents\")",
                                      timeout=15000)
                self.assertNotIn("Or write it yourself",
                                 app.inner_text("body"))
                app.screenshot(
                    path=str(shots / "06b-extension-done-documents.png"),
                    full_page=True)
                mixed = Path(self.data) / "mixed-cv.txt"
                mixed.write_text(
                    "Alex Example\nProfessional Summary\nDelivery manager.\n"
                    "Work Experience\nSenior Programme Manager, Acme Ltd\n"
                    "2021 - Present\n- Cut reporting time by 24%\n"
                    "Education\nBSc Computer Science\n",
                    encoding="utf-8")
                app.get_by_label(
                    "Upload files for Your CV").set_input_files(str(mixed))
                app.wait_for_selector("text=Your CV: 1 file received",
                                      timeout=15000)
                app.get_by_role(
                    "button", name="Continue to Writer").click()
                app.wait_for_selector("text=Your writer", timeout=20000)
                app.screenshot(
                    path=str(shots / "06c-documents-to-writer.png"),
                    full_page=True)
                pop = ctx.new_page()
                watch(pop)
                pop.goto(f"chrome-extension://{ext}/popup.html")
                pop.wait_for_timeout(2500)
                self.assertIn("Allow is on", pop.inner_text("body"))
                pop.screenshot(path=str(shots / "07-popup.png"),
                               full_page=True)
                pan = ctx.new_page()
                watch(pan)
                pan.goto(f"chrome-extension://{ext}/panel.html")
                pan.wait_for_timeout(2000)
                self.assertIn("buttons ready", pan.inner_text("body"))
                pan.screenshot(path=str(shots / "08-panel.png"),
                               full_page=True)

                ctx.route("https://acme.example/**",
                          lambda r: r.fulfill(status=200,
                                              content_type="text/html",
                                              body=HTML))
                form = ctx.new_page()
                watch(form)
                form.goto(FORM)
                form.wait_for_timeout(3000)
                form.screenshot(path=str(shots / "09-form-before.png"),
                                full_page=True)
                reply = pop.evaluate("""async (url) => {
                  const tabs = await chrome.tabs.query({});
                  const tab = tabs.find(t => t.url === url);
                  return await chrome.runtime.sendMessage(
                    {op: 'fill-tab', tabId: tab.id, url: tab.url});
                }""", FORM)
                self.assertTrue(reply and reply.get("ok"), reply)
                form.wait_for_timeout(10000)
                values = form.evaluate(
                    "({first:document.querySelector('[name=first]').value,"
                    "email:document.querySelector('[name=email]').value,"
                    "sponsor:document.querySelector('[name=sponsor]').value,"
                    "declare:document.querySelector('[name=declare]').checked,"
                    "submitted:window.submitted})")
                self.assertEqual(
                    {"first": "Alex", "email": "alex@example.com",
                     "sponsor": "Yes", "declare": False,
                     "submitted": False}, values)
                self.assertIn("3 fields filled", form.inner_text("body"))
                form.screenshot(path=str(shots / "10-form-filled.png"),
                                full_page=True)
            finally:
                ctx.close()

        trust = _api(f"/api/applications/{self.app_id}/trust-check")
        self.assertTrue(trust["ready"], trust)
        con = sqlite3.connect(self.db)
        filled = json.loads(con.execute(
            "SELECT filled_json FROM fill_sessions WHERE app_id=?",
            (self.app_id,)).fetchone()[0])
        con.close()
        self.assertNotIn("I declare this is true", filled)
        self.assertEqual([], errors)


if __name__ == "__main__":
    unittest.main()
