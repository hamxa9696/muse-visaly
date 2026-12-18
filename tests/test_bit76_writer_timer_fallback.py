"""Bit 76: frozen 0:00 timer + writer-down CV/letter fallback."""
import time
import unittest
from pathlib import Path
from unittest import mock

from ja import hosts, run, workflow
from ja.db import transaction
from ja.inputs import compile_profile, read_job, read_object
from ja.models import build_letter, build_models, fallback_letter_result
from ja.web import autofill, firstrun

FIXTURES = Path(__file__).parent / "fixtures"


class TimerTests(unittest.TestCase):
    def tearDown(self):
        firstrun._build.update(state="idle", stage=None, started=None,
                               started_mono=None, heartbeat_mono=None)

    def test_elapsed_monotonic_and_heartbeat_age(self):
        now = time.monotonic()
        firstrun._build.update(state="running", stage="writing",
                               started=time.time() - 9999,
                               started_mono=now - 65,
                               stage_started_mono=now - 30,
                               heartbeat_mono=now - 1, host="codex",
                               documents=4, attempt=1, error=None)
        build = firstrun.build_status()
        self.assertGreaterEqual(build["elapsed"], 65)
        self.assertGreaterEqual(build["stage_elapsed"], 30)
        self.assertLessEqual(build["heartbeat_age"], 2)
        self.assertFalse(build["stale"])
        self.assertNotIn("started_mono", build)

    def test_stale_heartbeat_named(self):
        now = time.monotonic()
        firstrun._build.update(state="running", stage="writing",
                               started_mono=now - 120,
                               stage_started_mono=now - 120,
                               heartbeat_mono=now - 60, error=None)
        self.assertTrue(firstrun.build_status()["stale"])


class FallbackLetterTests(unittest.TestCase):
    def test_fallback_passes_letter_checks(self):
        candidate, _ = compile_profile(
            read_object(FIXTURES / "profile.json"),
            (FIXTURES / "sources").resolve())
        job = read_job(read_object(FIXTURES / "job-uk.json"))
        model, brief = build_models(candidate, job)
        letter = build_letter(model, job, candidate, brief,
                              fallback_letter_result(brief))
        self.assertEqual("letter", letter["kind"])


class WriteLetterFallbackTests(unittest.TestCase):
    def test_writer_down_still_generates_docs(self):
        import tempfile
        import os
        from ja.db import candidate_root
        data = tempfile.mkdtemp(prefix="visaly-bit76-")
        with mock.patch.dict(os.environ, {"JA_DATA_HOME": data}):
            folder = candidate_root("synthetic", create=True)
            with transaction(folder, create=True) as db:
                staged = workflow.stage(db, folder,
                                        FIXTURES / "profile.json",
                                        FIXTURES / "sources")
                workflow.confirm(db, staged["digest"])
                job = workflow.import_job(db, FIXTURES / "job-uk.json")
                workflow.prepare(db, job["job_id"])

        def down(*_a, **_k):
            raise hosts.HostError("codex is not logged in")

        def fake_publish(folder_, application, models):
            destination = folder_ / "applications" / application
            destination.mkdir(parents=True, exist_ok=True)
            for name in ("cv.pdf", "letter.pdf"):
                (destination / name).write_bytes(b"synthetic")
            return destination
        with mock.patch.object(hosts, "ask", side_effect=down), \
                mock.patch("ja.workflow.publish", fake_publish):
            outcome = run.write_letter(folder, "codex", down)
        self.assertEqual("docs_ready", outcome["state"])
        self.assertEqual("fallback", outcome["tier"])
        self.assertEqual("VIS-WRITER-AUTH", outcome["writer_error"])
        docs = Path(outcome["documents"])
        self.assertTrue(any(docs.rglob("*.pdf")) or list(docs.iterdir()))


class CodeTests(unittest.TestCase):
    def test_autofill_plain_error_carries_code(self):
        self.assertIn("VIS-WRITER-AUTH",
                      autofill.plain_error("not logged in", "salary_estimate"))
        self.assertIn("VIS-WRITER-LIMIT",
                      autofill.plain_error("usage limit", "salary_estimate"))

    def test_probe_cached(self):
        hosts._probe_cache.clear()
        with mock.patch.object(hosts, "probe",
                               return_value=(True, "VIS-WRITER-OK", "ok", "1")) as probe:
            self.assertTrue(hosts.probe_cached("codex")[0])
            self.assertTrue(hosts.probe_cached("codex")[0])
            self.assertEqual(1, probe.call_count)


if __name__ == "__main__":
    unittest.main()
