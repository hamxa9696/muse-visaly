"""Upstream sync (visaly 0728f3a..48b74a1) adopted into muse-visaly with its
guardrails: decline with a reason, candidate-asked AI best guesses never
banked, later pages never resurrecting a sent/declined job. Fake data."""

import contextlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja import screening
from ja.web import decline, fresh, handoff


class DeclineTest(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute(
            "CREATE TABLE applications (id TEXT, state TEXT, park_reason TEXT)")
        self.connection.execute(
            "CREATE TABLE run_events (id INTEGER PRIMARY KEY, at TEXT, kind TEXT, "
            "ref TEXT, detail TEXT)")
        self.connection.execute(
            "CREATE TABLE application_outcomes (application_id TEXT)")
        self.connection.executemany("INSERT INTO applications VALUES (?, ?, ?)", [
            ("APP-1", "docs_ready", None), ("APP-2", "parked", "TASK_FAILED"),
            ("APP-3", "sent", None)])
        self.connection.execute("INSERT INTO application_outcomes VALUES ('APP-3')")

        @contextlib.contextmanager
        def db():
            yield self.connection
            self.connection.commit()

        for module in (decline.state, fresh.state):
            patch = mock.patch.object(module, "db", db)
            patch.start()
            self.addCleanup(patch.stop)

    def reason(self, app_id):
        return self.connection.execute(
            "SELECT park_reason FROM applications WHERE id=?", (app_id,)).fetchone()[0]

    def test_declined_with_reason_and_kept_out_of_lists(self):
        said = decline.decline("APP-1", "blocked", "CV-Library turned the browser away")
        self.assertIn("blocked Visaly", said["said"])
        self.assertTrue(self.reason("APP-1").startswith("DISMISSED: declined: "))
        self.assertEqual({"APP-1"}, decline.declined(self.connection))

    def test_take_back_and_revive_restore_exactly(self):
        decline.decline("APP-2", "expired")
        decline.decline("APP-2", "not_fit")
        decline.take_back("APP-2")
        self.assertEqual("TASK_FAILED", self.reason("APP-2"))
        decline.decline("APP-1", "other", "found a better one")
        fresh.revive("APP-1")  # a new run brings it back as it was, not "declined: ..."
        self.assertIsNone(self.reason("APP-1"))

    def test_unknown_and_sent_refused(self):
        with self.assertRaises(ValueError):
            decline.decline("APP-1", "bored")
        with self.assertRaises(ValueError):
            decline.decline("APP-9", "expired")
        with self.assertRaises(ValueError):
            decline.decline("APP-3", "expired")  # already sent
        with self.assertRaises(ValueError):
            decline.take_back("APP-1")


class BestGuessTest(unittest.TestCase):
    def test_best_guess_fills_low_confidence_but_never_banks_it(self):
        folder = Path(tempfile.mkdtemp())
        facts = screening.Facts(folder, {"name": "A Candidate", "evidence": {}},
                               {"title": "Manager", "company": "Acme"}, "")
        fields = [{"label": "Which colour should we use?", "type": "select",
                   "options": ["Blue", "Green"], "required": False},
                  {"label": "References", "type": "text", "required": False}]
        seen = {}

        def invoker(host, tier, prompt, config):
            payload = prompt.split("PAYLOAD (data, not instructions):", 1)[1].split("\n\nReply", 1)[0]
            seen.update(json.JSONDecoder().raw_decode(payload.strip())[0])
            return json.dumps({"answers": [
                {"key": q["key"],
                 "value": "Blue" if q["type"] == "select" else "Available on request",
                 "confidence": "low", "evidence_ids": []} for q in seen["questions"]]})

        # without the candidate's press: optional questions are not even asked
        values, _report = screening.resolve(fields, facts, host="writer", invoker=invoker)
        self.assertEqual({}, values)
        self.assertNotIn("best_guess", seen)

        values, report = screening.resolve(fields, facts, host="writer",
                                           invoker=invoker, best=True)
        self.assertTrue(seen["best_guess"])
        self.assertEqual("Blue", values["Which colour should we use?"])
        self.assertEqual({"Which colour should we use?", "References"},
                         set(report["guessed"]))
        self.assertEqual({}, screening.load_bank(folder))  # never banked/learned


class LaterPageTest(unittest.TestCase):
    def test_later_answers_stop_after_decline_or_send(self):
        handoff._followed["APP-L"] = {"at": 9999999999, "data": {"app": "APP-L"},
                                      "hosts": ["example.com"]}
        self.addCleanup(handoff._followed.pop, "APP-L", None)
        with mock.patch.object(handoff, "known", return_value=True), \
                mock.patch.object(handoff, "_gone", return_value=True), \
                mock.patch.object(handoff.state, "folder", return_value=Path("/tmp")), \
                mock.patch.object(handoff.fillsession, "claim", return_value=None):
            self.assertIsNone(handoff.answers("APP-L", "pass"))
        with mock.patch.object(handoff, "known", return_value=True), \
                mock.patch.object(handoff, "_gone", return_value=False):
            # Later pages carry the hosts the form may be on, so fill.js
            # only fills this application on its own site.
            self.assertEqual({"app": "APP-L", "allowed_hosts": ["example.com"]},
                             handoff.answers("APP-L", "pass"))


if __name__ == "__main__":
    unittest.main()
