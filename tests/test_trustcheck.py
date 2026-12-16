"""Bit 18: pre-submit trust check.

Every answer with provenance, changed-since-review, ready verdict gating
in Bit 10's words, duplicate warning (exact/fuzzy, no same-host false
alarm, declined respected), attachments, declaration guard, sensitive
flags, grouping with true counts, and the candidate's export. The check
never submits anything.
"""

import json
import tempfile
import unittest
from pathlib import Path

from ja import fillsession, inline, status, trustcheck
from ja.db import transaction

ROOT = Path(__file__).resolve().parents[1]
ANSWERS = {"Email": "alex@example.com", "Why us?": "Because reasons.",
           "Notice period": "4 weeks"}
SOURCES = {"Email": "rules", "Why us?": "model", "Notice period": "candidate"}


def check(**more):
    return trustcheck.build(answers=ANSWERS, sources=SOURCES, **more)


class ProvenanceTests(unittest.TestCase):
    def test_every_provenance_named_honestly(self):
        got = trustcheck.build(
            answers={"A": "1", "B": "2", "C": "3", "D": "4", "E": "5",
                     "F": "6", "G": "7"},
            sources={"A": "candidate", "B": "rules", "C": "learned",
                     "D": "model:writer", "E": "model", "F": "guided"},
            best_guesses=["E"])
        by_label = {i["label"]: i["provenance"] for i in got["items"]}
        self.assertEqual(by_label, {"A": "candidate", "B": "rule",
                                    "C": "learned", "D": "ai",
                                    "E": "best-guess", "F": "assisted",
                                    "G": "unknown"})  # never guessed as rules
        self.assertEqual(got["counts"]["best_guess"], 1)
        self.assertTrue(any("best guess" in w.lower()
                            for w in got["warnings"]))
        ai = next(i for i in got["items"] if i["label"] == "D")
        self.assertIn("ai", ai["flags"])

    def test_assisted_from_ledger_labels(self):
        got = trustcheck.from_record(
            {"answers": {"Drawn box": "Yes"}, "sources": {}},
            {"ledger": {"assisted_labels": ["Drawn box"]}, "parked": []})
        self.assertEqual(got["items"][0]["provenance"], "assisted")


class VerdictTests(unittest.TestCase):
    def test_ready_only_when_nothing_blocks(self):
        self.assertTrue(check()["ready"])
        self.assertIn("Ready to submit", check()["headline"])
        cases = [
            {"parked": [{"label": "Salary", "required": True}]},
            {"ledger": {"filled_ok": False,
                        "required_unaccounted": ["Drawn box"]}},
            {"steps": {"steps": [{"id": "a", "dispositions": {}}],
                       "current": "a", "stale": ["a"], "review": None}},
            {"steps": {"steps": [{"id": "a", "dispositions": {}}],
                       "current": "a", "stale": [],
                       "review": {"mismatched": ["Email"]}}},
            {"needs_cv": True},
            {"validation": [{"label": "Email",
                             "message": "the form shows an error"}]},
            {"expected_attachments": ["cv"], "attachments": []},
        ]
        for case in cases:
            got = check(**case)
            self.assertFalse(got["ready"], case)
            self.assertEqual(got["headline"], "Not ready to submit yet")
            self.assertTrue(got["blockers"], case)

    def test_optional_parked_and_resolved_validation_do_not_block(self):
        got = check(parked=[{"label": "Hobby", "required": False}],
                    validation=[{"label": "Email", "message": "x",
                                 "resolved": True}])
        self.assertTrue(got["ready"])

    def test_status_model_shares_the_verdict(self):
        blocked = status.derive({"state": "done", "parked": []},
                                trust=check(needs_cv=True))
        self.assertEqual(blocked["state"], "left-for-you")
        self.assertFalse(blocked["trust"]["ready"])
        ready = status.derive({"state": "done", "parked": []}, trust=check())
        self.assertEqual(ready["state"], "filled-check")
        self.assertIn("Ready to submit", ready["detail"])


class ChangedSinceReviewTests(unittest.TestCase):
    def test_edit_after_review_blocks_until_reswept(self):
        snapshot = {"swept_at": "2026-12-16T10:00:00+00:00",
                    "hashes": trustcheck.snapshot_hashes(ANSWERS)}
        edited = {**ANSWERS, "Notice period": "8 weeks"}
        got = trustcheck.build(answers=edited, sources=SOURCES,
                               review_snapshot=snapshot)
        self.assertEqual(got["changed_since_review"], ["Notice period"])
        self.assertFalse(got["ready"])
        item = next(i for i in got["items"] if i["label"] == "Notice period")
        self.assertIn("changed-since-review", item["flags"])
        # re-swept review with the new answer: ready again
        fresh = {"swept_at": "2026-12-16T11:00:00+00:00",
                 "hashes": trustcheck.snapshot_hashes(edited)}
        self.assertTrue(trustcheck.build(
            answers=edited, sources=SOURCES, review_snapshot=fresh)["ready"])

    def test_edit_timestamps_and_withdrawal(self):
        got = check(reviewed_at="2026-12-16T10:00:00+00:00",
                    edits=[{"label": "Email", "by": "ai",
                            "at": "2026-12-16T10:05:00+00:00"},
                           {"label": "Why us?", "by": "candidate",
                            "at": "2026-12-16T09:00:00+00:00"}])
        self.assertEqual(got["changed_since_review"], ["Email"])
        gone = trustcheck.build(
            answers={"Email": "a@b.c"},
            review_snapshot={"answers": {"Email": "a@b.c", "Why us?": "x"}})
        self.assertEqual(gone["changed_since_review"], ["Why us?"])


class DuplicateTests(unittest.TestCase):
    HISTORY = [
        {"app_id": "APP-1", "company": "Acme Ltd", "title": "Support Lead",
         "state": "sent", "at": "2026-12-01T09:00:00", "host": "acme.example"},
        {"app_id": "APP-2", "company": "Acme", "title": "Support Team Lead",
         "state": "sent", "host": "acme.example"},
        {"app_id": "APP-3", "company": "Acme", "title": "Warehouse Operative",
         "state": "sent", "host": "acme.example"},
        {"app_id": "APP-4", "company": "Beta", "title": "Support Lead",
         "state": "declined", "host": "beta.example"},
    ]

    def test_exact_fuzzy_and_no_same_host_false_alarm(self):
        got = trustcheck.duplicate_matches(
            "Acme", "Support Lead", "acme.example", self.HISTORY,
            app_id="APP-9")
        kinds = {(d["company"], d["kind"]) for d in got}
        self.assertIn(("Acme Ltd", "exact"), kinds)
        self.assertIn(("Acme", "fuzzy"), kinds)
        self.assertNotIn("Warehouse Operative", [d["title"] for d in got])

    def test_declined_respected_and_warning_never_blocks(self):
        got = check(company="Beta", title="Support Lead", history=self.HISTORY)
        self.assertTrue(got["ready"])  # warning only; candidate decides
        self.assertTrue(any("set aside" in d["words"]
                            for d in got["duplicates"]))
        sent = check(company="Acme", title="Support Lead",
                     history=self.HISTORY)
        self.assertTrue(sent["ready"])
        self.assertTrue(any("already have applied" in w
                            for w in sent["warnings"]))


class AttachmentAndDeclarationTests(unittest.TestCase):
    def test_missing_cv_blocks_wrong_version_warns(self):
        missing = check(expected_attachments=[{"kind": "cv"}],
                        attachments=[{"kind": "cv", "name": "CV.pdf",
                                      "attached": False}])
        self.assertFalse(missing["ready"])
        wrong = check(expected_attachments=[{"kind": "cv", "version": "v3"}],
                      attachments=[{"kind": "cv", "name": "CV.pdf",
                                    "version": "v2", "date": "2026-12-10",
                                    "attached": True}])
        self.assertTrue(wrong["ready"])
        self.assertTrue(any("version v2" in w for w in wrong["warnings"]))
        self.assertEqual(wrong["attachments"][0]["date"], "2026-12-10")

    def test_declaration_by_candidate_setting_and_foreign_tick(self):
        label = "I confirm the information is true"
        own = check(declarations=[{"label": label, "ticked": True,
                                   "ticked_by": "candidate"}])
        self.assertTrue(own["ready"])
        setting = check(declarations=[{"label": label, "ticked": True,
                                       "ticked_by": "candidate-setting"}])
        self.assertTrue(setting["ready"])
        foreign = check(declarations=[{"label": label, "ticked": True,
                                       "ticked_by": ""}])
        self.assertFalse(foreign["ready"])
        self.assertTrue(any("appears ticked" in b
                            for b in foreign["blockers"]))
        unticked = check(declarations=[{"label": label, "ticked": False}])
        self.assertFalse(unticked["ready"])
        self.assertTrue(any("only you can tick" in b
                            for b in unticked["blockers"]))


class SensitiveAndExportTests(unittest.TestCase):
    def test_sensitive_flagged_check_this(self):
        got = trustcheck.build(
            answers={"What is your gender?": "Prefer not to say",
                     "Are you authorised to work in the UK?": "Yes",
                     "Expected salary": "50000",
                     "Any criminal convictions?": "No",
                     "Referee email": "ref@example.com"},
            sources={k: "candidate" for k in
                     ["What is your gender?",
                      "Are you authorised to work in the UK?",
                      "Expected salary", "Any criminal convictions?",
                      "Referee email"]})
        self.assertEqual(got["counts"]["check_first"], 5)
        self.assertTrue(got["ready"])  # flagged, not blocked, never re-banked

    def test_long_list_grouping_true_counts(self):
        answers = {f"Question {n}": f"Answer {n}" for n in range(30)}
        got = trustcheck.build(answers=answers,
                               sources={k: "rules" for k in answers})
        self.assertEqual(got["counts"]["answers"], 30)
        group = got["groups"][0]
        self.assertEqual(group["count"], 30)
        self.assertTrue(group["collapsed"])
        self.assertEqual(len(group["items"]), 30)

    def test_export_has_provenance_warnings_and_no_secrets(self):
        got = trustcheck.build(
            answers={**ANSWERS, "Password": "hunter2",
                     "Verification code": "123456"},
            sources=SOURCES, best_guesses=["Why us?"], needs_cv=True)
        text = trustcheck.export_markdown(got, company="Acme",
                                          title="Support Lead")
        self.assertIn("Not ready to submit yet", text)
        self.assertIn("AI best guess", text)
        self.assertIn("Your answer", text)
        self.assertNotIn("hunter2", text)
        self.assertNotIn("123456", text)
        self.assertIn("never presses Submit", text)


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        with transaction(self.folder, create=True):
            pass

    def test_review_snapshot_then_inline_edit_flags_changed(self):
        app = "APP-trust1"
        (self.folder / "applications" / app).mkdir(parents=True)
        (self.folder / "applications" / app / "answers.json").write_text(
            json.dumps({"answers": ANSWERS, "sources": SOURCES,
                        "best_guesses": ["Why us?"]}), "utf-8")
        fillsession.start(self.folder, app, "https://acme.example/apply",
                          answers=ANSWERS)
        fillsession.record_steps(self.folder, app, {
            "steps": [], "review": {"matched": ["Email"], "mismatched": [],
                                    "not_shown": [], "clean": True,
                                    "swept_at": "2026-12-16T10:00:00+00:00"}})
        session = fillsession.get(self.folder, app)
        self.assertIn("Email", session["steps"]["review_snapshot"]["hashes"])
        # re-reporting the same sweep after an edit must not clear the flag
        result = inline.answer(self.folder, app,
                               {"Notice period": "8 weeks",
                                "Why us?": "My own words."})
        self.assertIn("Notice period",
                      result["trust"]["changed_since_review"])
        self.assertFalse(result["trust"]["ready"])
        edited = next(i for i in result["trust"]["items"]
                      if i["label"] == "Why us?")
        self.assertEqual(edited["provenance"], "candidate")  # no longer a guess
        fillsession.record_steps(self.folder, app, {
            "steps": [], "review": {"matched": [], "mismatched": [],
                                    "not_shown": [], "clean": True,
                                    "swept_at": "2026-12-16T10:00:00+00:00"}})
        session = fillsession.get(self.folder, app)
        self.assertEqual(session["steps"]["review_snapshot"]["swept_at"],
                         "2026-12-16T10:00:00+00:00")

    def test_record_result_keeps_trust_facts_and_blocks_done_on_cv(self):
        app = "APP-trust2"
        fillsession.start(self.folder, app, "https://acme.example/apply",
                          answers=ANSWERS)
        session = fillsession.record_result(self.folder, app, {
            "ok": True, "filled_labels": ["Email"], "left": [],
            "attached": [], "needs_cv": True,
            "declarations": [{"label": "I agree to the terms",
                              "ticked": True, "ticked_by": "",
                              "required": True}]})
        self.assertEqual(session["state"], "parked")
        facts = session["steps"]["trust"]
        self.assertTrue(facts["needs_cv"])
        self.assertEqual(facts["declarations"][0]["ticked_by"], "")

    def test_surfaces_carry_the_same_verdict(self):
        desk = (ROOT / "web/src/components/Desk.tsx").read_text("utf-8")
        self.assertIn("Pre-submit check", desk)
        self.assertIn("aria-live", desk)
        self.assertIn("answer-inline", desk)  # one-tap edit, guarded path
        panel = (ROOT / "src/ja/web/panel.js").read_text("utf-8")
        self.assertIn("status.trust", panel)
        fill = (ROOT / "src/ja/web/fill.js").read_text("utf-8")
        self.assertIn("AI best guess", fill)
        self.assertIn("declarationsNow", fill)
        self.assertIn("swept_at", fill)


if __name__ == "__main__":
    unittest.main()
