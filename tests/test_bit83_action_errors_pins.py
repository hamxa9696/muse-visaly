"""Bit83 workstream C: banned-pattern ratchet, shared error shape,
installer pinning path.

- ActionButton/confirmEffect/errors exist and the migrated screens
  (Settings/Setup/Desk/FormAnswers) carry no raw async handlers;
  the baseline only fell (raw 14 -> 3, onclick-api 13 -> 4).
- Backend errors are {code, userMessage, detail} with detail still
  the same plain string older bundles read, on trust-check, task
  cancel and both salary endpoints.
- verify_pins catches planted broken pins (control) and passes the
  real locks; hash-locking/signing stay named UNPROVEN in the doc.
Synthetic data only.
"""
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from ja.web import app as webapp
from ja.web import errors, firstrun

ROOT = Path(__file__).resolve().parent.parent
HEADERS = {"host": "127.0.0.1:8765", "x-visaly-app": "1"}
ANSWERS = {"city": "London", "languages": [{"code": "en", "level": "C1"}],
           "target_countries": ["GB"], "role_families": ["project_delivery"],
           "needs_sponsorship": True, "notice_period": "1 month"}


def load_script(name):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def assert_shape(case, response, status, code):
    case.assertEqual(status, response.status_code, response.text)
    body = response.json()
    case.assertEqual(code, body.get("code"), body)
    case.assertIsInstance(body.get("userMessage"), str, body)
    case.assertTrue(body["userMessage"].strip(), body)
    # Backward compat: detail is the same plain string as before.
    case.assertEqual(body["userMessage"], body.get("detail"), body)
    return body


class ErrorShapeEndpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="visaly-bit83-")
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"JA_DATA_HOME": self.tmp.name,
                                           "JA_NO_NOTIFY": "1"})
        env.start()
        self.addCleanup(env.stop)
        firstrun.start("Alex Example", "alex@example.com")
        self.http = TestClient(webapp.app, raise_server_exceptions=False)

    def test_trust_check_unknown_carries_code_and_plain_detail(self):
        body = assert_shape(
            self, self.http.get("/api/applications/APP-nope/trust-check",
                                headers=HEADERS),
            404, "unknown_application")
        self.assertEqual("Unknown application.", body["detail"])

    def test_cancel_unknown_task_carries_code(self):
        assert_shape(
            self, self.http.post("/api/tasks/nope/cancel", json={},
                                 headers=HEADERS),
            404, "unknown_task")

    def test_invalid_salary_carries_code_and_saves_nothing(self):
        body = assert_shape(
            self, self.http.post(
                "/api/setup/answers", headers=HEADERS,
                json={**ANSWERS, "salary_floor": {"GBP": "lots"}}),
            400, "salary_invalid")
        self.assertIn("salary", body["detail"].lower())

    def test_salary_estimate_without_countries_carries_code(self):
        # No goals saved in this fresh folder and none sent: the
        # salary estimate refuses plainly, with its own code.
        assert_shape(
            self, self.http.post("/api/fill/salary", json={},
                                 headers=HEADERS),
            400, "salary_countries_missing")

    def test_generic_errors_are_shaped_too(self):
        assert_shape(self, self.http.get("/api/no-such-thing",
                                         headers=HEADERS),
                     404, "http_404")
        assert_shape(
            self, self.http.get("/api/overview?brief=notabool",
                                headers=HEADERS),
            422, "invalid_request")


class ErrorHelperTests(unittest.TestCase):
    def test_body_shape_and_detail_mirror(self):
        body = errors.error_body("unknown_task", "Unknown task.",
                                 status=404)
        self.assertEqual({"code": "unknown_task",
                          "userMessage": "Unknown task.",
                          "detail": "Unknown task."}, body)

    def test_bad_code_falls_back_to_status(self):
        self.assertEqual("http_500",
                         errors.clean_code("Not A Code!", 500))
        self.assertEqual("unknown_error", errors.clean_code(None))

    def test_plain_detail_never_a_container_repr(self):
        for value in (["One.", {"msg": "Two."}], {"userMessage": "Hi."},
                      None, "", {"unexpected": 1}):
            text = errors.plain_detail(value)
            self.assertIsInstance(text, str)
            self.assertTrue(text.strip(), value)
            self.assertNotIn("{", text)

    def test_api_error_body(self):
        with self.assertRaises(errors.ApiError) as caught:
            errors.raise_error(404, "unknown_application",
                               "Unknown application.")
        self.assertEqual(404, caught.exception.status)
        self.assertEqual("unknown_application",
                         caught.exception.body()["code"])


class VerifyPinsTests(unittest.TestCase):
    def test_real_locks_verify_and_hashes_named_unproven(self):
        # Bit 84: hashes landed, so no UNPROVEN hash note remains;
        # every pin must carry hashes under --require-hashes.
        verify_pins = load_script("verify_pins")
        problems, notes, counts = verify_pins.verify(
            root=ROOT, require_hashes=True)
        self.assertEqual([], problems)
        self.assertGreaterEqual(counts["python_pins"], 30)
        self.assertEqual(counts["python_pins"],
                         counts["python_hashed"])
        self.assertFalse(any("UNPROVEN" in note for note in notes),
                         notes)

    def test_planted_broken_pins_are_caught(self):
        verify_pins = load_script("verify_pins")
        _pins, problems = verify_pins.parse_lock(
            "fastapi>=0.128\nuvicorn==0.58.0\nuvicorn==0.58.0\n"
            "starlette==1.11.2 --hash=sha256:nothex\n")
        joined = "; ".join(problems)
        self.assertIn("unpinned", joined)
        self.assertIn("duplicate", joined)
        self.assertIn("malformed hash", joined)

    def test_hashed_pin_parses(self):
        verify_pins = load_script("verify_pins")
        pins, problems = verify_pins.parse_lock(
            "uvicorn==0.58.0 \\\n    --hash=sha256:" + "a" * 64 + "\n")
        self.assertEqual([], problems)
        self.assertEqual(1, len(pins["uvicorn"]["hashes"]))

    def test_signing_doc_names_unproven_and_owner_certs(self):
        doc = (ROOT / "docs/INSTALLER-PINNING-SIGNING.md").read_text("utf-8")
        for needle in ("UNPROVEN", "notarytool", "Authenticode",
                       "signtool", "verify_pins.py", "--require-hashes",
                       "attest-build-provenance", "Developer ID"):
            self.assertIn(needle, doc)


class FrontendContractTests(unittest.TestCase):
    def read(self, rel):
        return (ROOT / rel).read_text("utf-8")

    def test_action_button_contract(self):
        source = self.read("web/src/components/ActionButton.tsx")
        for needle in ("running.current", "aria-busy", "pendingLabel",
                       "successLabel", 'role="alert"', "confirmEffect",
                       "parseErrorShape", "finally"):
            self.assertIn(needle, source)

    def test_confirm_effect_never_throws_and_names_endings(self):
        source = self.read("web/src/confirmEffect.ts")
        for needle in ('"confirmed"', '"cancelled"', '"error"',
                       "parseErrorShape"):
            self.assertIn(needle, source)

    def test_error_parser_shape(self):
        source = self.read("web/src/errors.ts")
        for needle in ("parseErrorShape", "userMessage", "VisalyError",
                       "plainError"):
            self.assertIn(needle, source)
        api = self.read("web/src/api.ts")
        self.assertIn("parseErrorShape", api)
        self.assertIn('export { plainError }', api)

    def test_migrated_screens_have_no_raw_async_handlers(self):
        for rel in ("web/src/pages/Settings.tsx", "web/src/pages/Setup.tsx",
                    "web/src/components/Desk.tsx",
                    "web/src/components/FormAnswers.tsx"):
            source = self.read(rel)
            self.assertNotIn("onClick={async", source, rel)
            self.assertIn("ActionButton", source, rel)

    def test_baseline_only_fell(self):
        baseline = json.loads(
            (ROOT / "quality/banned-baseline.json").read_text("utf-8"))
        totals = {name: sum(per.values())
                  for name, per in baseline["counts"].items()}
        # bit82 totals were raw 14, onclick-api 13, except-pass 78.
        self.assertLessEqual(totals["raw-async-onclick"], 3)
        self.assertLessEqual(totals["onclick-api-call"], 4)
        self.assertLessEqual(totals["except-pass"], 119)  # bit85: detector widened to comment forms; audited total, falls only
        for rel in ("web/src/pages/Settings.tsx", "web/src/pages/Setup.tsx",
                    "web/src/components/Desk.tsx",
                    "web/src/components/FormAnswers.tsx"):
            self.assertNotIn(
                rel, baseline["counts"]["raw-async-onclick"], rel)


if __name__ == "__main__":
    unittest.main()
