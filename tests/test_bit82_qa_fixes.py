"""Bit 82: QA findings F1-F4 (Verifier report bit81-1) stay fixed.

F1 trust-check must refuse a nonexistent application plainly, never
"Ready to submit". F2 no silent/false success: cancelling a task that
does not exist, invalid salary floors, and a document whose text is
cut at the reading limit all say so plainly. F3 set-up Step 1 copy
must not contradict itself and the slow-API loading state has words.
F4 the browser harness closes its server socket.
Synthetic data only.
"""
import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from ja import onboard, setupchecks
from ja.web import app as webapp
from ja.web import firstrun, vault

ROOT = Path(__file__).resolve().parent.parent
HEADERS = {"host": "127.0.0.1:8765", "x-visaly-app": "1"}
ANSWERS = {"city": "London", "languages": [{"code": "en", "level": "C1"}],
           "target_countries": ["GB"], "role_families": ["project_delivery"],
           "needs_sponsorship": True, "notice_period": "1 month"}


class CandidateCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="visaly-bit82-")
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"JA_DATA_HOME": self.tmp.name,
                                           "JA_NO_NOTIFY": "1"})
        env.start()
        self.addCleanup(env.stop)
        firstrun.start("Alex Example", "alex@example.com")
        self.http = TestClient(webapp.app, raise_server_exceptions=False)


class TrustCheckUnknownTests(CandidateCase):
    def test_unknown_application_is_refused_plainly_not_ready(self):
        r = self.http.get("/api/applications/APP-nope/trust-check",
                          headers=HEADERS)
        self.assertEqual(404, r.status_code, r.text)
        self.assertEqual("Unknown application.", r.json()["detail"])
        self.assertNotIn("Ready to submit", r.text)

    def test_traversal_id_is_refused_plainly(self):
        r = self.http.get("/api/applications/..%2F..%2Fetc/trust-check",
                          headers=HEADERS)
        self.assertIn(r.status_code, (404, 422), r.text)
        self.assertNotIn("Ready to submit", r.text)

    def test_empty_record_and_session_never_reads_ready(self):
        from ja import trustcheck
        check = trustcheck.from_record({}, None, app_id="APP-nope")
        self.assertFalse(check["ready"], check)
        self.assertTrue(check["blockers"], check)


class CancelUnknownTaskTests(CandidateCase):
    def test_cancel_nonexistent_task_is_not_ok(self):
        r = self.http.post("/api/tasks/nope/cancel", json={}, headers=HEADERS)
        self.assertEqual(404, r.status_code, r.text)
        self.assertIsInstance(r.json()["detail"], str)
        self.assertNotIn('"ok": true', r.text.replace(" ", " ").lower()
                         .replace('"ok":true', '"ok": true'))


class SalaryFloorHonestyTests(CandidateCase):
    def test_invalid_salary_floors_are_plain_errors_not_silent_keeps(self):
        ok = self.http.post("/api/setup/answers", headers=HEADERS,
                            json={**ANSWERS, "salary_floor": {"GBP": 55000}})
        self.assertEqual(200, ok.status_code, ok.text)
        for bad in (-999999, 0, 10 ** 15, "lots", 55000.5, True, "²"):
            with self.subTest(salary=bad):
                r = self.http.post(
                    "/api/setup/answers", headers=HEADERS,
                    json={**ANSWERS, "salary_floor": {"GBP": bad}})
                self.assertEqual(400, r.status_code, r.text)
                self.assertIn("salary", r.json()["detail"].lower())
        # the stored value is still the last accepted one, and a valid
        # whole amount (number or digit string) still saves
        r = self.http.post("/api/setup/answers", headers=HEADERS,
                           json={**ANSWERS, "salary_floor": {"GBP": "56000"}})
        self.assertEqual(200, r.status_code, r.text)
        saved = json.loads((Path(self.tmp.name) / "candidates" / "alex-example"
                            / "onboarding" / "setup-answers.json")
                           .read_text("utf-8"))
        self.assertEqual({"GBP": 56000}, saved["salary_floor"])

    def test_one_bad_currency_rejects_the_whole_salary(self):
        r = self.http.post("/api/setup/answers", headers=HEADERS, json={
            **ANSWERS, "salary_floor": {"GBP": "²", "EUR": "50000"}})
        self.assertEqual(400, r.status_code, r.text)


class DocumentTruncationTests(CandidateCase):
    def test_oversized_document_warns_it_was_cut(self):
        big = base64.b64encode(b"B" * (onboard.MAX_TEXT + 500_000)).decode()
        r = self.http.post("/api/documents", headers=HEADERS, json={
            "name": "big.txt", "folder": "CV", "data": big})
        self.assertEqual(200, r.status_code, r.text[:300])
        body = r.json()
        self.assertEqual(onboard.MAX_TEXT, body["characters"])
        self.assertTrue(body["warning"], body)
        self.assertIn("cut", body["warning"].lower())
        self.assertTrue(body.get("truncated"), body)

    def test_normal_document_has_no_cut_warning(self):
        data = base64.b64encode(
            ("Alex Example\nSenior Manager, Northwind 2020-2024\n"
             "Experience and skills. " * 10).encode()).decode()
        result = vault.upload("cv.txt", data, "CV")
        self.assertFalse(result.get("truncated"), result)
        self.assertNotIn("cut", (result["warning"] or "").lower())


class SetupCopyTests(unittest.TestCase):
    def test_step1_needs_you_copy_does_not_contradict_itself(self):
        checks = {
            "python_ready": True, "chrome": {"found": False},
            "writers": {}, "writer_linked": False,
            "local_writer": {"state": "missing"},
            "extension": {}, "profile": {}, "form_database": {},
            "checked_at": "2026-12-21T00:00:00+00:00", "system": "other",
        }
        step = setupchecks.derive(checks)["steps"][0]
        self.assertEqual("needs_you", step["state"])
        words = " ".join([step["plain"], *step["proof"],
                          step.get("action") or "", *step["manual"]])
        self.assertNotIn("You do not need to do anything", words)
        self.assertIn("Chrome", words)

    def test_slow_api_loading_state_has_plain_checking_words(self):
        gate = (ROOT / "web/src/components/Gate.tsx").read_text("utf-8")
        self.assertIn("Visaly is checking", gate)
        main = (ROOT / "web/src/main.tsx").read_text("utf-8")
        self.assertIn("Loading this page", main)
        self.assertRegex(main, r"Loading this page…|Loading this page\.\.\.")


class HarnessSocketTests(unittest.TestCase):
    def test_browser_harness_closes_its_server_socket(self):
        filler = (ROOT / "tests/test_filler.py").read_text("utf-8")
        self.assertIn("server_close()", filler)


if __name__ == "__main__":
    unittest.main()
