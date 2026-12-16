"""Live proof harness (Muse Visaly Bit 11).

Proof points: counts/outcome derive from the fill session, ledger and
field events (the candidate only adds corrections + failure category);
the taxonomy is fixed and validated; no answer, email, token, URL query
or employer wording can enter the scorecard, the export, a snapshot or a
generated fixture; a failure snapshot becomes a zoo-shaped fixture.
"""

import json
import tempfile
import unittest
from pathlib import Path

from ja import fillsession, formlearn, liveproof
from ja.db import transaction

SECRET = "candidate.secret@example.com"
TOKEN = "tok_0123456789abcdef0123456789abcdef"


class LiveProofTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        with transaction(self.folder, create=True):
            pass

    def session_with_result(self, app="APP-1", ok=True):
        fillsession.start(self.folder, app,
                          f"https://boards.greenhouse.io/acme/jobs/1?token={TOKEN}",
                          {"Full name": "Real Candidate", "Email": SECRET})
        fillsession.record_result(self.folder, app, {
            "ok": ok,
            "filled_labels": ["Full name", "Email"],
            "left": ["Notice period"],
            "reasons": {"Notice period": "only you know"},
            "ledger": {"counts": {"filled": 2, "parked": 1, "honeypot": 0,
                                  "not-a-question": 1, "uninspectable": 0},
                       "questions": 3, "disagreements": 0,
                       "required_unaccounted": ["Notice period"],
                       "parked": [{"label": "Notice period", "required": True}],
                       "complete": True, "filled_ok": False, "submit_ok": False,
                       "timing": {"total_ms": 4200, "slow": False}},
        })
        formlearn.record_fields(self.folder, app,
                                "https://boards.greenhouse.io/acme/jobs/1", [
                                    {"label": "Full name", "type": "text",
                                     "outcome": "filled"},
                                    {"label": "Email", "type": "email",
                                     "outcome": "changed"},
                                    {"label": "Notice period", "type": "select",
                                     "outcome": "left"},
                                ])

    # ---------------------------------------------------------- scorecard

    def test_counts_and_outcome_derive_from_session_ledger_and_events(self):
        self.session_with_result()
        row = liveproof.record(self.folder, app_id="APP-1", feature="bit11",
                               failure="understanding")
        self.assertEqual("boards.greenhouse.io", row["host"])
        self.assertEqual("greenhouse", row["ats"])
        # required parked box: never filled-check, whatever ok said
        self.assertEqual("left-for-you", row["outcome"])
        self.assertEqual((3, 2, 1, 1, 1), (row["found"], row["filled"],
                                           row["parked"], row["wrong"],
                                           row["required_unaccounted"]))
        self.assertEqual(4.2, row["elapsed_s"])
        self.assertNotIn("APP-1", json.dumps(row))  # app is a hash
        self.assertNotIn(SECRET, json.dumps(row))
        self.assertNotIn(TOKEN, json.dumps(row))

    def test_manual_corrections_and_failure_win_over_derivation(self):
        self.session_with_result()
        row = liveproof.record(self.folder, app_id="APP-1", wrong=2,
                               failure="validation", outcome="left-for-you")
        self.assertEqual(2, row["wrong"])
        self.assertEqual("validation", row["failure"])

    def test_manual_run_without_a_session(self):
        row = liveproof.record(
            self.folder, url=f"https://acme.wd3.myworkdayjobs.com/x?code={TOKEN}",
            feature="multi-step", failure="login", outcome="left-for-you",
            found=20, filled=14, parked=6, wrong=1,
            required_unaccounted=2, elapsed_s=180, stalls=2)
        self.assertEqual("acme.wd3.myworkdayjobs.com", row["host"])
        self.assertEqual("workday", row["ats"])
        self.assertEqual("bit7", row["feature"])  # alias normalised
        self.assertNotIn(TOKEN, json.dumps(row))

    def test_taxonomy_and_shapes_are_validated(self):
        base = dict(host="jobs.example.com", outcome="error", found=1)
        for kwargs in ({"failure": "annoying"}, {"outcome": "submitted"},
                       {"feature": "bit99"}, {"ats": "acme"},
                       {"found": -1}, {"found": 1, "filled": 2},
                       {"found": 2, "filled": 1, "wrong": 2},
                       {"elapsed_s": -5}, {"host": "not a host!!"}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                liveproof.record(self.folder, **{**base, **kwargs})
        self.assertEqual([], liveproof.list_runs(self.folder))
        self.assertEqual(
            {"login", "consent", "overlay", "discovery", "driver",
             "understanding", "validation", "review", "vision", "slow",
             "other"}, set(liveproof.FAILURES))
        for definition in liveproof.FAILURES.values():
            self.assertGreater(len(definition), 30)  # plain definitions

    def test_latest_app_finds_the_run_just_watched(self):
        self.assertEqual("", liveproof.latest_app(self.folder))
        self.session_with_result()
        self.assertEqual("APP-1", liveproof.latest_app(self.folder))

    def test_record_unknown_app_without_host_refuses_plainly(self):
        with self.assertRaises(ValueError):
            liveproof.record(self.folder, app_id="APP-nope")

    def test_list_summary_and_export(self):
        self.session_with_result()
        liveproof.record(self.folder, app_id="APP-1", feature="bit11",
                         failure="understanding")
        liveproof.record(self.folder, host="jobs.lever.co",
                         outcome="filled-check", found=5, filled=5, parked=0,
                         wrong=0, required_unaccounted=0, elapsed_s=30)
        runs = liveproof.list_runs(self.folder)
        self.assertEqual(2, len(runs))
        totals = liveproof.summary(self.folder)
        self.assertEqual(8, totals["found"])
        self.assertEqual(7, totals["filled"])
        self.assertEqual({"understanding": 1, "none": 1}, totals["by_failure"])
        text = liveproof.export_markdown(self.folder)
        self.assertIn("boards.greenhouse.io", text)
        self.assertIn("filled-check", text)
        self.assertIn("**understanding**", text)
        for leak in (SECRET, TOKEN, "Real Candidate", "Notice period",
                     "token=", "https://"):
            self.assertNotIn(leak, text)

    def test_export_redacts_a_poisoned_row(self):
        with transaction(self.folder) as connection:
            connection.execute(
                "INSERT INTO live_proof_runs(recorded_at, host, ats, outcome,"
                " found) VALUES ('2026-12-16T00:00:00+00:00', ?, 'other',"
                " 'error', 1)", (SECRET,))
        text = liveproof.export_markdown(self.folder)
        self.assertNotIn(SECRET, text)
        self.assertIn("[removed]", text)

    def test_waiting_session_records_as_left_for_you_never_filled(self):
        fillsession.start(self.folder, "APP-2", "https://jobs.example.com/x")
        fillsession.wait_for_candidate(self.folder, "APP-2", "signin")
        row = liveproof.record(self.folder, app_id="APP-2", failure="login")
        self.assertEqual("left-for-you", row["outcome"])

    # ---------------------------------------------------------- snapshot

    def test_snapshot_genericises_wording_options_and_drops_values(self):
        snap = liveproof.snapshot([
            {"label": "Your first name", "kind": "text", "required": True,
             "value": "Real", "answer": SECRET},
            {"label": "Why does Acme's secret roadmap excite you?",
             "kind": "textarea", "value": "prose about me"},
            {"label": "Department", "kind": "select",
             "options": ["Secret Team Alpha", "Secret Team Beta"]},
            {"label": "Willing to travel", "kind": "radio",
             "options": ["Yes", "No"]},
            {"label": "Password", "kind": "password", "value": TOKEN},
            {"label": "Are you a robot?", "kind": "checkbox"},
            {"label": f"Email us at {SECRET}", "kind": "text"},
        ], host="boards.greenhouse.io", failure="driver", feature="bit11")
        text = json.dumps(snap)
        for leak in (SECRET, TOKEN, "Acme", "roadmap", "Secret Team",
                     "prose about me", "Password", "robot"):
            self.assertNotIn(leak, text)
        labels = [c["label"] for c in snap["controls"]]
        self.assertEqual("First name", labels[0])
        self.assertTrue(labels[1].startswith("Question "))
        self.assertEqual(["Option 1", "Option 2"],
                         snap["controls"][2]["options"])
        self.assertEqual(["Yes", "No"], snap["controls"][3]["options"])
        self.assertEqual(5, len(snap["controls"]))  # password+robot dropped
        self.assertEqual("greenhouse", snap["ats"])

    def test_snapshot_sensitive_labels_keep_shape_not_words_or_hash(self):
        snap = liveproof.snapshot([
            {"label": "Expected salary in GBP", "kind": "text",
             "required": True, "disposition": "parked"},
            {"label": "Gender", "kind": "select", "options": ["A", "B"]},
        ], host="jobs.example.com")
        for control in snap["controls"]:
            self.assertTrue(control["label"].startswith("Question "))
            self.assertEqual("", control["category"])
            self.assertEqual("", control["fingerprint"])
        self.assertNotIn("salary", json.dumps(snap).lower())

    def test_snapshot_for_app_uses_recorded_structure_only(self):
        self.session_with_result()
        snap = liveproof.snapshot_for_app(self.folder, "APP-1",
                                          failure="understanding")
        text = json.dumps(snap)
        for leak in (SECRET, TOKEN, "Real Candidate"):
            self.assertNotIn(leak, text)
        kinds = {c["label"]: c["kind"] for c in snap["controls"]}
        self.assertEqual("email", kinds.get("Email"))
        self.assertEqual("select", kinds.get("Notice period"))
        parked = [c for c in snap["controls"] if c["label"] == "Notice period"]
        self.assertTrue(parked[0]["required"])

    def test_snapshot_rejects_bad_taxonomy(self):
        with self.assertRaises(ValueError):
            liveproof.snapshot([], failure="nope")
        with self.assertRaises(ValueError):
            liveproof.snapshot([], host="not a host!!")

    # ---------------------------------------------------------- fixture

    def sample_snapshot(self):
        return liveproof.snapshot([
            {"label": "Full name", "kind": "text", "required": True},
            {"label": "Email address", "kind": "email", "required": True},
            {"label": "Department", "kind": "combobox", "required": True,
             "options": ["Alpha", "Beta", "Gamma"], "disposition": "parked",
             "reason_code": "unread"},
            {"label": "Willing to travel", "kind": "radio",
             "options": ["Yes", "No"]},
            {"label": "Resume", "kind": "file", "required": True},
            {"label": "Signature", "kind": "signature", "required": True},
        ], host="boards.greenhouse.io", failure="driver", feature="bit11")

    def test_fixture_from_snapshot_is_zoo_shaped_and_fictional(self):
        made = liveproof.fixture_from_snapshot(self.sample_snapshot(),
                                               "live-capture-greenhouse-driver")
        html, entry = made["html"], made["manifest_entry"]
        self.assertEqual("live-capture-greenhouse-driver", entry["id"])
        self.assertEqual("fixtures/live-capture-greenhouse-driver.html",
                         entry["file"])
        self.assertGreaterEqual(len(entry["controls"]), 3)
        self.assertEqual(["Signature"], entry["parked"])
        self.assertIn('id="expect"', html)
        self.assertIn("zooCombo", html)
        self.assertIn("zooUpload", html)
        self.assertIn("zooSignature", html)
        self.assertIn("TODO", html)
        self.assertNotRegex(html, r'<(?:script|link|iframe|img)[^>]+'
                                  r'(?:src|href)="https?://')
        for leak in (SECRET, TOKEN, "Alpha", "Beta", "Gamma"):
            self.assertNotIn(leak, html)
        expect = json.loads(html.split('type="application/json">')[1]
                            .split("</script>")[0])
        self.assertLessEqual(set(expect["read"]) | set(expect["parked"]),
                             set(entry["controls"]))
        self.assertEqual("Alex Rivera", expect["answers"]["Full name"])
        self.assertIsNone(expect["answers"]["Resume"])

    def test_fixture_pads_small_snapshots_and_refuses_poison(self):
        snap = liveproof.snapshot(
            [{"label": "Department", "kind": "select", "options": ["A"]}],
            host="jobs.example.com")
        made = liveproof.fixture_from_snapshot(snap, "live-capture-small")
        self.assertGreaterEqual(len(made["manifest_entry"]["controls"]), 3)
        poisoned = {"format": liveproof.SNAPSHOT_FORMAT, "version": 1,
                    "ats": "other", "failure": "driver", "controls": [
                        {"label": SECRET, "kind": "text",
                         "options": [TOKEN]}]}
        made = liveproof.fixture_from_snapshot(poisoned, "live-capture-poison")
        self.assertNotIn(SECRET, made["html"])
        self.assertNotIn(TOKEN, made["html"])
        with self.assertRaises(ValueError):
            liveproof.fixture_from_snapshot({"format": "nope"}, "x-1")
        with self.assertRaises(ValueError):
            liveproof.fixture_from_snapshot(snap, "Bad Id!")


if __name__ == "__main__":
    unittest.main()
