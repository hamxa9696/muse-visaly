"""Bit 59 backend: salary estimate and profile compile fail in plain
words with a next step, salvage what is sound, and never leak
TASK_FAILED / validator wording to the page."""

import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from ja import hosts, onboard
from ja.inputs import compile_profile
from ja.web import autofill

ANSWERS = {"name": "Alex Morgan", "email": "alex@example.com",
           "city": "Bristol", "languages": {"en": "C1"},
           "target_countries": ["GB"], "role_families": ["project_delivery"]}


def profile_folder(tmp, *, answers=True, document="Project Manager at "
                   "Northwind. Cut reporting time by 24%."):
    folder = Path(tmp)
    source_dir = onboard.workspace(folder)
    if answers:
        (source_dir / onboard.ANSWERS_FILE).write_text(
            json.dumps(ANSWERS), "utf-8")
    if document is not None:
        (source_dir / "cv.txt").write_text(document, "utf-8")
        (folder / "onboarding" / "cv.txt.txt").write_text(document, "utf-8")
    return folder


class SalaryNormaliseTests(unittest.TestCase):
    def test_countries_in_any_shape(self):
        self.assertEqual(autofill.normalize_countries("GB"), ["GB"])
        self.assertEqual(autofill.normalize_countries("uk, United Arab Emirates"),
                         ["GB", "AE"])
        self.assertEqual(autofill.normalize_countries(
            ["Pakistan", "AE", "ae", 7, None, "not a country"]), ["PK", "AE"])
        self.assertEqual(autofill.normalize_countries(None), [])
        self.assertEqual(autofill.normalize_countries({"GB": 1}), [])

    def test_roles_in_any_shape_and_empty(self):
        self.assertEqual(autofill.normalize_roles("project_delivery"),
                         [autofill.ROLE_TITLES["project_delivery"]])
        self.assertEqual(autofill.normalize_roles(["Delivery Manager", ""]),
                         ["Delivery Manager"])
        self.assertEqual(autofill.normalize_roles(None), [])
        self.assertEqual(autofill.normalize_roles(42), [])

    def test_currency_for_gulf_and_pakistan_targets(self):
        self.assertEqual(autofill.CURRENCY["AE"], "AED")
        self.assertEqual(autofill.CURRENCY["SA"], "SAR")
        self.assertEqual(autofill.CURRENCY["PK"], "PKR")


class SalaryCheckTests(unittest.TestCase):
    def test_string_figures_and_missing_currency_are_read(self):
        value = autofill.check_salary({"estimates": [
            {"country": "United Arab Emirates", "low": "180,000",
             "typical": "240k", "high": 300000}],
            "floor": {"AED": "200,000", "USD": 54000}}, {"AE"})
        self.assertEqual(value["estimates"][0]["currency"], "AED")
        self.assertEqual(value["estimates"][0]["typical"], 240000)
        self.assertEqual(value["missing"], [])

    def test_salvage_keeps_sound_estimates(self):
        # missing PK, duplicate AE, unordered figures, no USD floor:
        # strict fails, salvage keeps the one sound estimate
        raw = {"estimates": [
            {"country": "AE", "currency": "AED", "low": 300000,
             "typical": 180000, "high": 240000},
            {"country": "AE", "currency": "AED", "low": 1,
             "typical": 2, "high": 3}],
            "floor": {}}
        with self.assertRaises(ValueError):
            autofill.check_salary(raw, {"AE", "PK"})
        value = autofill.salvage_salary(raw, {"AE", "PK"})
        self.assertEqual(value["estimates"], [
            {"country": "AE", "currency": "AED", "low": 180000,
             "typical": 240000, "high": 300000}])
        self.assertEqual(value["missing"], ["PK"])
        self.assertIn("AED", value["floor"])
        self.assertNotIn("USD", value["floor"])  # never invented

    def test_salvage_never_relabels_wrong_currency(self):
        raw = {"estimates": [{"country": "AE", "currency": "EUR",
                              "low": 40000, "typical": 50000, "high": 60000}]}
        self.assertIsNone(autofill.salvage_salary(raw, {"AE"}))
        self.assertIsNone(autofill.salvage_salary({}, {"AE"}))
        self.assertIsNone(autofill.salvage_salary("junk", {"AE"}))


class SalaryEstimateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def estimate(self, goals, raw, **kwargs):
        def fake_ask(folder, kind, payload, validate, schema):
            self.payload = payload
            try:
                return validate(raw), "codex"
            except ValueError:
                raise ValueError(autofill.plain_error(
                    "TASK_FAILED:salary_estimate: give one estimate",
                    "salary_estimate")) from None

        with mock.patch("ja.web.firstrun._answers", return_value=goals), \
                mock.patch.object(autofill, "_ask", side_effect=fake_ask):
            return autofill.estimate_salary(self.folder, **kwargs)

    def test_no_countries_is_a_plain_next_step(self):
        with mock.patch("ja.web.firstrun._answers", return_value={}):
            with self.assertRaisesRegex(ValueError, "Pick the countries"):
                autofill.estimate_salary(self.folder, countries=[])

    def test_partial_answer_is_saved_not_errored(self):
        result = self.estimate(
            {"target_countries": "AE, PK", "role_families": []},
            {"estimates": [{"country": "AE", "currency": "AED",
                            "low": 180000, "typical": 240000,
                            "high": 300000}], "floor": {}})
        self.assertEqual(result["missing"], ["PK"])
        saved = autofill.salary(self.folder)
        self.assertEqual(saved["by"], "salvaged")
        self.assertIn("AED", saved["floor"])
        # roles fell back to the defaults, currencies are the countries' own
        self.assertTrue(self.payload["roles"])
        self.assertEqual(self.payload["countries"],
                         [{"code": "AE", "currency": "AED"},
                          {"code": "PK", "currency": "PKR"}])

    def test_unknown_country_currency_is_not_labelled_eur(self):
        self.estimate({"target_countries": ["ZZ"]},
                      {"estimates": [{"country": "ZZ", "currency": "EUR",
                                      "low": 1, "typical": 2, "high": 3}],
                       "floor": {"USD": 2}})
        self.assertEqual(self.payload["countries"],
                         [{"code": "ZZ", "currency": None}])


class PlainErrorTests(unittest.TestCase):
    def test_old_raw_errors_are_plain(self):
        for raw in ("TASK_FAILED:salary_estimate: floor needs a USD figure too",
                    "The model step stopped: ValueError: give one estimate"):
            plain = autofill.plain_error(raw, "salary_estimate")
            self.assertNotIn("TASK_FAILED", plain)
            self.assertNotIn("ValueError", plain)
            self.assertIn("Goals", plain)
        plain = autofill.plain_error(
            "TASK_FAILED:compile_profile: A profile needs a role and at "
            "least one achievement.")
        self.assertNotIn("TASK_FAILED", plain)
        self.assertIn("type one role", plain)

    def test_task_failed_message_has_no_machine_code(self):
        error = hosts.TaskFailed("compile_profile", "some detail")
        self.assertNotIn("TASK_FAILED", str(error))
        self.assertEqual(error.code, "TASK_FAILED:compile_profile")
        self.assertEqual(error.detail, "some detail")

    def test_job_state_sanitises_saved_errors(self):
        row = {"status": "failed",
               "error": "TASK_FAILED:salary_estimate: give one estimate",
               "finished_at": "2026-12-18"}
        connection = mock.Mock()
        connection.execute.return_value.fetchone.return_value = row
        db = mock.MagicMock()
        db.return_value.__enter__.return_value = connection
        with mock.patch.object(autofill.state, "db", db):
            state = autofill.job_state()
        self.assertNotIn("TASK_FAILED", state["salary"]["error"])

    def test_writer_unavailable_and_limit_and_login(self):
        with mock.patch("ja.writer.build.choose_host", return_value=None), \
                mock.patch("ja.writer.llm.complete",
                           side_effect=urllib.error.URLError("refused")):
            with self.assertRaisesRegex(ValueError, "No writer is ready"):
                autofill._ask(Path("."), "salary_estimate", {},
                              lambda r: r, {})
        for failure, words in (
                (hosts.TaskFailed("salary_estimate", "give one estimate"),
                 "usable form"),
                (hosts.HostLimit("limit"), "reached its limit"),
                (hosts.HostError("please login"), "not signed in")):
            with mock.patch("ja.writer.build.choose_host",
                            return_value="codex"), \
                    mock.patch.object(hosts, "ask", side_effect=failure):
                with self.assertRaisesRegex(ValueError, words) as caught:
                    autofill._ask(Path("."), "salary_estimate", {},
                                  lambda r: r, {})
                self.assertNotIn("TASK_FAILED", str(caught.exception))


class FillRouteTests(unittest.TestCase):
    def test_route_normalises_and_fails_plainly_without_countries(self):
        from fastapi import HTTPException

        from ja.web import app

        with mock.patch.object(autofill, "start",
                               return_value={"task": 1}) as start:
            app.fill("salary", {"countries": "United Arab Emirates, Pakistan",
                                "roles": "project_delivery"})
        self.assertEqual(start.call_args[0][1]["countries"], ["AE", "PK"])
        with mock.patch("ja.web.firstrun._answers", return_value={}), \
                mock.patch.object(app.state, "folder", return_value=Path(".")):
            with self.assertRaises(HTTPException) as caught:
                app.fill("salary", {"countries": []})
        self.assertIn("Pick the countries", caught.exception.detail)


class ProfileCompileTests(unittest.TestCase):
    def test_empty_and_partial_drafts_are_told_apart(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = profile_folder(tmp)
            source = onboard.workspace(folder).resolve()
            cases = [
                ({}, "empty profile"),
                ({"evidence": []}, "no job role or achievement"),
                ({"evidence": [{"id": "A", "type": "achievement",
                                "description": "Did a thing.",
                                "bullet": "Did a thing.", "parent_id": "R",
                                "skills": ["Delivery"], "source": "cv.txt",
                                "source_span": "x"}]},
                 "found no job role"),
            ]
            for raw, words in cases:
                with self.assertRaisesRegex(ValueError, words) as caught:
                    compile_profile(raw, source)
                self.assertNotIn("TASK_FAILED", str(caught.exception))
                self.assertIn("type one role", str(caught.exception))

    def test_no_answers_no_documents_unreadable_documents(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = profile_folder(tmp, answers=False, document=None)
            with self.assertRaisesRegex(ValueError, "Save your goals"):
                onboard.compile_payload(folder)
        with tempfile.TemporaryDirectory() as tmp:
            folder = profile_folder(tmp, document=None)
            with self.assertRaisesRegex(ValueError, "Add your documents"):
                onboard.compile_payload(folder)
        with tempfile.TemporaryDirectory() as tmp:
            folder = profile_folder(tmp, document="   ")
            with self.assertRaisesRegex(ValueError, "could not read any words"):
                onboard.compile_payload(folder)

    def test_writer_empty_answer_is_plain_not_task_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = profile_folder(tmp)
            invoker = lambda *a: "{}"  # noqa: E731
            with self.assertRaisesRegex(ValueError, "empty profile") as caught:
                onboard.compile_and_stage(folder, invoker=invoker)
            self.assertNotIn("TASK_FAILED", str(caught.exception))

    def test_sound_draft_with_mechanical_gaps_is_repaired(self):
        draft = {"evidence": [
            {"id": "R1", "type": "role", "title": "Project Manager",
             "company": "Northwind", "city": "Bristol", "start": "2021",
             "end": "present", "description": "Project Manager at Northwind.",
             "source": "onboarding/sources/cv.txt.txt"},
            {"id": "A1", "type": "achievement",
             "description": "Cut reporting time by 24%.",
             "source": "cv.txt"}]}
        with tempfile.TemporaryDirectory() as tmp:
            folder = profile_folder(tmp)
            staged = onboard.compile_and_stage(
                folder, invoker=lambda *a: json.dumps(draft))
            self.assertTrue(staged["digest"])
            saved = json.loads((folder / "onboarding"
                                / "profile-draft.json").read_text("utf-8"))
            self.assertEqual(saved["name"], "Alex Morgan")  # from answers
            self.assertTrue(saved["positionings"])  # built from the role


class ManualProfileTests(unittest.TestCase):
    def test_typed_role_and_achievement_stage_for_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = profile_folder(tmp, document=None)
            staged = onboard.manual_profile(folder, {
                "title": "Delivery Manager", "company": "Northwind",
                "start": "2021-06",
                "achievement": "Cut reporting time by 24% by automating "
                               "the weekly report.",
                "skills": "Delivery, Reporting"})
            self.assertTrue(staged["manual"])
            staged_file = json.loads((folder / "onboarding"
                                      / "staged.json").read_text("utf-8"))
            self.assertEqual(staged_file["digest"], staged["digest"])

    def test_missing_fields_are_plain_next_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = profile_folder(tmp, document=None)
            for body, words in (
                    ({}, "job title"),
                    ({"title": "Manager"}, "company"),
                    ({"title": "Manager", "company": "Northwind"},
                     "one thing you achieved"),
                    ({"title": "Manager", "company": "Northwind",
                      "achievement": "Did things.", "start": "soon"},
                     "when the job started")):
                with self.assertRaisesRegex(ValueError, words):
                    onboard.manual_profile(folder, body)

    def test_manual_endpoint_stages_and_returns_status(self):
        from ja.web import app

        with tempfile.TemporaryDirectory() as tmp:
            folder = profile_folder(tmp, document=None)
            with mock.patch.object(app.firstrun, "current",
                                   return_value=("alex", folder)), \
                    mock.patch.object(app.firstrun, "status",
                                      return_value={"step": "profile"}):
                result = app.setup_profile_manual({
                    "title": "Delivery Manager", "company": "Northwind",
                    "start": "2021-06", "achievement": "Shipped the thing."})
            self.assertEqual(result, {"step": "profile"})


if __name__ == "__main__":
    unittest.main()
