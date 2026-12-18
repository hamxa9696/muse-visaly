"""Bit 71: writer error taxonomy, payload honesty, cancel race."""
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ja import hosts, onboard  # noqa: E402


class TaxonomyTests(unittest.TestCase):
    CASES = [
        ("401 Unauthorized", "VIS-WRITER-AUTH"),
        ("Invalid API key provided", "VIS-WRITER-AUTH"),
        ("OAuth token expired", "VIS-WRITER-AUTH"),
        ("429 Too Many Requests", "VIS-WRITER-LIMIT"),
        ("codex timed out.", "VIS-WRITER-TIMEOUT"),
        ("Stopped to save your writer limit: cap", "VIS-WRITER-BUDGET"),
        ("unknown model gpt-x", "VIS-WRITER-MODEL"),
        ("unrecognized flag --foo", "VIS-WRITER-MODEL"),
        ("Permission denied", "VIS-WRITER-PERMISSION"),
        ("codex could not be started: [Errno 2]", "VIS-WRITER-START"),
        ("DNS resolution failed", "VIS-WRITER-NETWORK"),
        ("529 overloaded", "VIS-WRITER-NETWORK"),
        ("did not return a JSON object", "VIS-WRITER-SHAPE"),
    ]

    def test_each_failure_gets_its_own_plain_step(self):
        for text, code in self.CASES:
            with self.subTest(text=text):
                got, words = hosts.classify_error(hosts.HostError(text))
                self.assertEqual(code, got)
                self.assertLessEqual(len(words), 280)
                plain = onboard.plain_profile_error(hosts.HostError(text))
                self.assertIn(code, plain)
                self.assertNotIn("could not verify the draft", plain)

    def test_work_authorisation_is_not_an_auth_error(self):
        plain = onboard.plain_profile_error(
            hosts.TaskFailed("compile_profile",
                             "work_authorisation needs a role and achievement"))
        self.assertNotIn("VIS-WRITER-AUTH", plain)


class PayloadTests(unittest.TestCase):
    def _folder(self, tmp):
        folder = Path(tmp)
        sources = onboard.workspace(folder)
        (sources / onboard.ANSWERS_FILE).write_text(json.dumps(
            {"name": "Alex", "city": "London", "salary_floor": {"GBP": 1},
             "secret_note": "x" * 5000}), "utf-8")
        return folder, sources

    def test_notes_materialised_junk_skipped_answers_trimmed(self):
        with TemporaryDirectory() as tmp:
            folder, sources = self._folder(tmp)
            onboarding = sources.parent
            (onboarding / "candidate-interview-notes.txt").write_text(
                "Delivery Manager at Northwind Ltd in London since 2021. "
                "Led a team of six and shipped 30 products for clients.", "utf-8")
            (onboarding / "junk.txt").write_text("hi", "utf-8")
            (sources / "cv.pdf").write_bytes(b"%PDF")
            (onboarding / "cv.pdf.txt").write_text(
                "Alex Rivera\nDelivery Manager at Northwind Ltd, London, "
                "2021 to now.\n- Led a team of six, shipped 30 products.\n"
                + "Experience detail. " * 600, "utf-8")
            payload = onboard.compile_payload(folder)
            self.assertIn("candidate-interview-notes", payload["sources"])
            self.assertTrue((sources / "candidate-interview-notes.txt").is_file())
            self.assertNotIn("junk", payload["sources"])
            self.assertNotIn("secret_note", payload["answers"])
            self.assertNotIn("salary_floor", payload["answers"])
            cv = next(d for d in payload["documents"] if d["name"] == "cv.pdf")
            self.assertTrue(cv["truncated"])
            self.assertGreater(cv["original_chars"], 9000)


class CancelTests(unittest.TestCase):
    def test_cancel_keeps_running_until_worker_stops(self):
        from ja.web import firstrun
        with firstrun._lock:
            firstrun._build.update(state="running", stage="waiting-writer",
                                   error=None, started=0)
        firstrun._cancel.clear()
        try:
            with unittest.mock.patch.object(firstrun, "status",
                                            return_value={"build": dict(firstrun._build)}):
                firstrun.cancel_build()
            self.assertEqual("running", firstrun._build["state"])
            self.assertEqual("cancelling", firstrun._build["stage"])
        finally:
            with firstrun._lock:
                firstrun._build.update(state="idle", stage=None)
            firstrun._cancel.clear()


if __name__ == "__main__":
    unittest.main()
