"""Resumable fill sessions (Muse Visaly Bit 1): park at a login wall, sign in
whenever, and filling resumes by itself — no manual retry, no lost answers."""

import tempfile
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from ja import fillsession
from ja.db import transaction
from ja.web import handoff

URL = "https://acme.wd3.myworkdayjobs.com/job/1"
ANSWERS = {"Email": "candidate@example.com", "First name": "Alex",
           "Password": "never-kept", "Verification code": "123456"}


class FillSessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        with transaction(self.folder, create=True):
            pass
        patch = mock.patch.object(handoff.state, "folder", return_value=self.folder)
        patch.start()
        self.addCleanup(patch.stop)
        for held in (handoff._slots, handoff._signin, handoff._stale):
            held.clear()
            self.addCleanup(held.clear)

    def park(self, app="APP-aaaaaa", kind="signin", url=URL):
        fillsession.start(self.folder, app, url, answers=ANSWERS, portal="workday")
        fillsession.transition(self.folder, app, "filling")
        session, told = fillsession.wait_for_candidate(self.folder, app, kind, url=url)
        return session, told

    def age(self, app, **fields):
        with transaction(self.folder) as connection:
            for name, value in fields.items():
                connection.execute(f"UPDATE fill_sessions SET {name} = ? WHERE app_id = ?",
                                   (value, app))

    # -- the record itself -------------------------------------------------
    def test_session_survives_restart_and_never_keeps_a_password_or_code(self):
        session, told = self.park()
        self.assertTrue(told)
        self.assertEqual("waiting-login", session["state"])
        self.assertEqual("candidate@example.com", session["answers"]["Email"])
        self.assertNotIn("Password", session["answers"])
        self.assertNotIn("Verification code", session["answers"])
        # a fresh read (app restarted, browser closed) sees the same thread
        again = fillsession.get(self.folder, "APP-aaaaaa")
        self.assertEqual(session["answers"], again["answers"])
        self.assertEqual([again["app_id"]],
                         [s["app_id"] for s in fillsession.waiting(self.folder)])
        # told once: parking at the same gate again does not nag
        _session, told = fillsession.wait_for_candidate(self.folder, "APP-aaaaaa", "signin")
        self.assertFalse(told)

    def test_gate_kinds_are_recognised_and_worded_plainly(self):
        cases = {
            "two_factor": ("", "Enter the verification code from your authenticator app"),
            "email_code": ("", "Check your email: we sent you a sign-in link"),
            "create_account": ("", "Create an account to apply"),
            "sso": ("https://acme.okta.com/login", "Sign in with Google"),
            "session_expired": ("", "Your session has expired. Please sign in again"),
            "signin": ("", "Sign in"),
        }
        for kind, (url, text) in cases.items():
            with self.subTest(kind=kind):
                self.assertEqual(kind, fillsession.classify(url=url, text=text,
                                                            has_password=True))
                self.assertIn(kind, fillsession.REASONS)
        self.assertEqual("waiting-login", fillsession.state_for_gate("two_factor"))
        self.assertEqual("waiting-user", fillsession.state_for_gate("robot"))
        self.assertEqual("", fillsession.classify(text="Apply for this job"))

    def test_never_signs_in_expires_gracefully(self):
        self.park()
        past = (datetime.now(UTC) - timedelta(hours=1)).isoformat(timespec="seconds")
        self.age("APP-aaaaaa", expires_at=past)
        self.assertEqual([], fillsession.waiting(self.folder))
        self.assertEqual("expired", fillsession.get(self.folder, "APP-aaaaaa")["state"])
        self.assertIsNone(fillsession.claim(self.folder, "APP-aaaaaa"))

    def test_claim_is_single_flight_and_a_vanished_browser_frees_it(self):
        self.park()
        self.assertIsNotNone(fillsession.claim(self.folder, "APP-aaaaaa"))
        self.assertIsNone(fillsession.claim(self.folder, "APP-aaaaaa"))  # duplicate trigger
        past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat(timespec="seconds")
        self.age("APP-aaaaaa", claim_until=past)  # browser closed mid-resume
        self.assertEqual(["APP-aaaaaa"],
                         [s["app_id"] for s in fillsession.waiting(self.folder)])
        self.assertIsNotNone(fillsession.claim(self.folder, "APP-aaaaaa"))

    def test_reconcile_kept_wiped_changed_and_new(self):
        session, _ = self.park()
        page = [{"label": "Email", "value": "candidate@example.com"},
                {"label": "First name", "value": ""},
                {"label": "Notice period", "value": "4 weeks"}]
        found = fillsession.reconcile(session, page)
        self.assertEqual(["Email"], found["kept"])
        self.assertEqual(["First name"], found["wiped"])
        self.assertEqual(["Notice period"], found["new"])
        changed = fillsession.reconcile(
            session, [{"label": "Email", "value": "other@example.com"}])
        self.assertEqual(["Email"], changed["changed"])  # candidate's: left alone

    # -- the candidate-browser flow ---------------------------------------
    def test_login_an_hour_later_resumes_without_manual_retry(self):
        self.park()
        # an hour passes; the in-memory sign-in wait is long gone, the app restarted
        handoff._signin.clear()
        good, build = handoff.token(), handoff.build_of("window")
        pending = handoff.pending("window", good, build)["forms"]
        self.assertEqual([{"app": "APP-aaaaaa", "url": URL, "waiting": True}], pending)
        data = {"app": "APP-aaaaaa", "url": URL, "answers": ANSWERS}
        with mock.patch.object(handoff, "payload", return_value=data):
            self.assertEqual(data, handoff.answers("APP-aaaaaa", good))
            # a second tab asking at the same moment cannot fill it twice
            self.assertIsNone(handoff.answers("APP-aaaaaa", good))
        result = {"ok": True, "filled": 2, "filled_labels": ["Email", "First name"],
                  "left": ["Notice period"], "reasons": {"Notice period": "only you know"},
                  "host": "acme.wd3.myworkdayjobs.com"}
        with mock.patch.object(handoff, "_resume_others"):
            self.assertTrue(handoff.done("APP-aaaaaa", result, good))
        session = fillsession.get(self.folder, "APP-aaaaaa")
        self.assertEqual("done", session["state"])
        self.assertEqual(["Email", "First name"], session["filled"])
        self.assertEqual("Notice period", session["parked"][0]["label"])
        # Bit 22: a filled form is still offered as surviving, so a reload
        # or crash before Submit resumes it; the agent only takes it on
        # the form's own address or its claimed tab
        self.assertEqual([{"app": "APP-aaaaaa", "url": URL, "surviving": True}],
                         handoff.pending("window", good, build)["forms"])

    def test_expiry_mid_form_parks_again_and_resumes_again(self):
        self.park()
        good = handoff.token()
        with mock.patch.object(handoff, "payload",
                               return_value={"app": "APP-aaaaaa", "url": URL}):
            self.assertIsNotNone(handoff.answers("APP-aaaaaa", good))
        # the portal signed the candidate out between steps
        result = {"ok": False, "signin": True, "gate": False,
                  "gate_kind": "session_expired", "host": "acme.wd3.myworkdayjobs.com"}
        self.assertTrue(handoff.done("APP-aaaaaa", result, good))
        session = fillsession.get(self.folder, "APP-aaaaaa")
        self.assertEqual(("waiting-login", "session_expired"),
                         (session["state"], session["gate_kind"]))
        self.assertIn("signed you out", session["reason"])
        with mock.patch.object(handoff, "payload",
                               return_value={"app": "APP-aaaaaa", "url": URL}):
            self.assertIsNotNone(handoff.answers("APP-aaaaaa", good))

    def test_one_login_unblocks_every_waiting_form_on_the_portal_in_order(self):
        for app in ("APP-aaaaaa", "APP-bbbbbb", "APP-cccccc"):
            self.park(app=app, url=f"https://acme.wd3.myworkdayjobs.com/job/{app[-1]}")
        self.park(app="APP-dddddd", url="https://other.example.com/apply")
        opened = []
        def fake_open(app_id, caller=None):
            assert caller == "walker: resume after sign-in", caller
            opened.append(app_id)
            fillsession.record_result(self.folder, app_id, {"ok": True, "filled": 1})
            return {"ok": True}
        with mock.patch.object(handoff, "open_filled", side_effect=fake_open):
            handoff._resume_others("acme.wd3.myworkdayjobs.com", "APP-aaaaaa")
            deadline = time.time() + 10
            while len(opened) < 2 and time.time() < deadline:
                time.sleep(0.05)
        # Wait for the resume thread itself to finish: it holds the
        # database open, and Windows cannot delete the folder under it.
        deadline = time.time() + 10
        while time.time() < deadline:
            if handoff._resuming.acquire(blocking=False):
                handoff._resuming.release()
                break
            time.sleep(0.05)
        else:
            self.fail("resume thread did not finish")
        self.assertEqual(["APP-bbbbbb", "APP-cccccc"], opened)  # ordered, no stampede
        self.assertEqual("waiting-login",
                         fillsession.get(self.folder, "APP-dddddd")["state"])

    def test_heartbeat_reports_waiting_and_expiry(self):
        self.park()
        good = handoff.token()
        beat = handoff.session("APP-aaaaaa", good)
        self.assertEqual("waiting-login", beat["state"])
        self.assertGreater(beat["expires_in"], 6 * 24 * 3600)
        self.assertIsNone(handoff.session("APP-aaaaaa", "guess"))
        past = (datetime.now(UTC) - timedelta(hours=1)).isoformat(timespec="seconds")
        self.age("APP-aaaaaa", expires_at=past)
        self.assertEqual("expired", handoff.session("APP-aaaaaa", good)["state"])

    def test_no_database_degrades_to_no_session_not_a_broken_form(self):
        bare = Path(self.tmp.name) / "bare"
        bare.mkdir()
        self.assertIsNone(fillsession.start(bare, "APP-aaaaaa", URL, ANSWERS))
        self.assertEqual([], fillsession.waiting(bare))
        self.assertIsNone(fillsession.claim(bare, "APP-aaaaaa"))


if __name__ == "__main__":
    unittest.main()
