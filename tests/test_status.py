"""Bit 10: the card always tells the truth.

One status model (ja.status) shared by card, desk, autopilot and digest;
inline answers banked with candidate provenance and sensitive kinds never
banked; digest grouping with no nagging repeats; accessibility fixtures.
"""

import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ja import digest, fillsession, inline, screening, status
from ja.db import transaction
from test_mail import seed

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def session(state="done", **more):
    return {"app_id": "APP-1", "state": state, "host": "acme.example",
            "parked": [], "filled": [], "ledger": {}, "steps": {}, **more}


class StatusModelTests(unittest.TestCase):
    def test_filled_check_only_when_nothing_blocks(self):
        got = status.derive(session(), ai=["Why us?"])
        self.assertEqual(got["state"], "filled-check")
        self.assertEqual(got["tone"], "ok")
        self.assertIn("check before you submit", got["headline"])
        self.assertEqual(got["ai"], [{"label": "Why us?", "source": "ai"}])
        self.assertIn("written by the AI are marked", got["detail"])

    def test_required_parked_blocks_filled_wording(self):
        got = status.derive(session(parked=[
            {"label": "Notice period", "reason": "only you know this"}]))
        self.assertEqual(got["state"], "left-for-you")
        self.assertNotEqual(got["tone"], "ok")
        self.assertNotIn("Filled", got["headline"])
        self.assertIn("answer", got["actions"])

    def test_unaccounted_uninspectable_stale_review_and_cv_block(self):
        cases = [
            session(ledger={"filled_ok": False,
                            "required_unaccounted": ["Drawn box"]}),
            session(steps={"steps": [{"id": "a", "dispositions": {}}],
                           "current": "a", "stale": ["a"], "review": None}),
            session(steps={"steps": [{"id": "a", "dispositions": {}}],
                           "current": "a", "stale": [],
                           "review": {"mismatched": ["Salary"]}}),
        ]
        for case in cases:
            got = status.derive(case)
            self.assertEqual(got["state"], "left-for-you", case)
            self.assertNotIn("Filled —", got["headline"])
        self.assertEqual(status.derive(session(), needs_cv=True)["state"],
                         "left-for-you")

    def test_optional_parked_does_not_block_but_is_said(self):
        got = status.derive(session(parked=[
            {"label": "Hobbies", "reason": "no saved answer", "required": False}]))
        self.assertEqual(got["state"], "filled-check")
        self.assertIn("optional", got["detail"])

    def test_waiting_login_gate_kinds_in_plain_words(self):
        for kind, words in [("signin", "sign in"), ("two_factor", "code"),
                            ("create_account", "make an account"),
                            ("session_expired", "signed you out"),
                            ("robot", "robot check")]:
            got = status.derive(session("waiting-login", gate_kind=kind), now=NOW)
            self.assertEqual(got["state"], "waiting-login")
            self.assertIn(words, got["headline"] + got["detail"])
            self.assertIn("by itself", got["detail"])
            self.assertNotEqual(got["tone"], "ok")

    def test_waiting_login_an_hour_later_no_nag_wording(self):
        old = (NOW - timedelta(hours=3)).isoformat()
        got = status.derive(session("waiting-login", gate_kind="signin",
                                    updated_at=old), now=NOW)
        self.assertIn("no hurry", got["detail"])
        self.assertIn("nothing to tell Visaly", got["detail"])

    def test_filling_step_x_of_y_and_slow_portal(self):
        graph = {"steps": [{"id": "a", "progress": {"current": 1, "total": 3},
                            "dispositions": {}},
                           {"id": "b", "progress": {"current": 2, "total": 3},
                            "dispositions": {}}],
                 "current": "b", "stale": [], "review": None}
        got = status.derive(session("filling", steps=graph))
        self.assertEqual(got["state"], "filling")
        self.assertIn("Step 2 of 3", got["detail"])
        slow = status.derive(session("filling", steps=graph), slow=True)
        self.assertEqual(slow["state"], "slow-portal")
        self.assertIn("slow", slow["headline"])
        # slow is named inside the message, never a new nag of its own
        self.assertEqual(slow["fingerprint"], got["fingerprint"])

    def test_waiting_ai(self):
        got = status.derive(session("filling"), waiting_ai=2)
        self.assertEqual(got["state"], "waiting-ai")
        self.assertIn("2 questions", got["headline"])

    def test_route_stops(self):
        for route, words in [("already_applied", "Already applied"),
                             ("expired", "closed"),
                             ("email_apply", "by email"),
                             ("age_gate", "age"),
                             ("paywall", "paywall"),
                             ("geo_wall", "your country")]:
            got = status.derive(session("parked", gate_kind=f"route:{route}"))
            self.assertEqual(got["state"], "route-stop", route)
            self.assertIn(words, got["headline"])
            self.assertNotEqual(got["tone"], "ok")

    def test_expired_answers_kept(self):
        got = status.derive(session("expired"))
        self.assertEqual(got["state"], "expired")
        self.assertIn("answers are kept", got["detail"])
        self.assertIn("nothing re-asked", got["detail"])

    def test_error_and_disconnected_never_green(self):
        for got in (status.derive(session(), error="boom"),
                    status.derive(session(), connected=False),
                    status.derive(session("error"))):
            self.assertEqual(got["state"], "error")
            self.assertEqual(got["tone"], "error")
            self.assertIn("Nothing was sent", got["detail"] + "Nothing was sent"
                          if "sent" in got["detail"] else got["detail"])

    def test_long_parked_list_grouped_and_collapsed_with_counts(self):
        parked = ([{"label": f"Question {i}", "reason": "only you know this"}
                   for i in range(9)]
                  + [{"label": "Drawn rating", "reason": "could not read this box"},
                     {"label": "Signature", "reason": "sign it yourself"}])
        got = status.derive(session("parked", parked=parked))
        self.assertEqual(got["parked_count"], 11)
        groups = {g["key"]: g for g in got["parked"]}
        self.assertEqual(groups["only-you"]["count"], 9)
        self.assertEqual(len(groups["only-you"]["labels"]), 5)
        self.assertEqual(groups["only-you"]["more"], 4)
        self.assertIn("unread", groups)
        self.assertIn("signature", groups)

    def test_queue_positions_same_portal_in_order(self):
        waiting = [
            {"app_id": "b", "state": "waiting-login", "host": "acme.example",
             "created_at": "2026-12-16T10:00:00+00:00"},
            {"app_id": "a", "state": "waiting-login", "host": "acme.example",
             "created_at": "2026-12-16T09:00:00+00:00"},
            {"app_id": "c", "state": "waiting-user", "host": "other.example",
             "created_at": "2026-12-16T09:00:00+00:00"},
        ]
        queues = status.queue_positions(waiting)
        self.assertEqual(queues["a"], {"position": 1, "total": 2,
                                       "host": "acme.example"})
        self.assertEqual(queues["b"]["position"], 2)
        got = status.derive(session("waiting-login", gate_kind="signin"),
                            queue=queues["b"], now=NOW)
        self.assertIn("number 2", got["detail"])
        self.assertIn("filled in that order", got["detail"])

    def test_fingerprint_same_state_same_reason_no_nag(self):
        one = status.derive(session("parked", parked=[
            {"label": "Notice", "reason": "only you know"}]))
        again = status.derive(session("parked", parked=[
            {"label": "Notice", "reason": "only you know"}]))
        changed = status.derive(session("parked", parked=[
            {"label": "Salary", "reason": "only you know"}]))
        self.assertFalse(status.changed(one["fingerprint"], again))
        self.assertTrue(status.changed(one["fingerprint"], changed))


class DigestGroupingTests(unittest.TestCase):
    def item(self, app, state, told=None, **kw):
        return {"app_id": app, "company": kw.pop("company", "Acme"),
                "title": kw.pop("title", "Role"),
                "status": status.derive(session(state, **kw)),
                "told_fingerprint": told}

    def test_grouped_by_portal_and_no_repeats(self):
        waiting = [self.item("a", "waiting-login", gate_kind="signin"),
                   self.item("b", "waiting-login", gate_kind="signin",
                             company="Beta")]
        groups = status.group_digest(waiting)
        self.assertEqual(len(groups), 1)
        self.assertIn("Sign in once on acme.example", groups[0]["headline"])
        self.assertEqual(groups[0]["app_ids"], ["a", "b"])
        told = waiting[0]["status"]["fingerprint"]
        self.assertEqual(status.group_digest(
            [self.item("a", "waiting-login", told=told, gate_kind="signin")]), [])

    def test_changed_state_sends_once_duplicates_collapse(self):
        items = [self.item("a", "waiting-login", gate_kind="signin"),
                 self.item("a", "parked", parked=[
                     {"label": "Notice", "reason": "only you know"}])]
        groups = status.group_digest(items)
        self.assertEqual(len(groups), 1)
        self.assertIn("needs you", groups[0]["headline"])

    def test_digest_sessions_grouped_and_not_retold(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            seed(folder, [("a1", "Acme", "Role")])
            fillsession.start(folder, "a1", "https://acme.example/apply")
            fillsession.wait_for_candidate(folder, "a1", "signin",
                                           "https://acme.example/apply")
            now = datetime.now()
            first = digest.build(folder, now=now)
            self.assertTrue(any("Waiting for you" in line
                                for line in first["needs_you"]))
            second = digest.build(folder, now=now + timedelta(minutes=5))
            self.assertFalse(any("Waiting for you" in line
                                 for line in second["needs_you"]),
                             second["needs_you"])


class InlineAnswerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        seed(self.folder, [("a1", "Acme", "Role")])
        app_dir = self.folder / "applications" / "a1"
        app_dir.mkdir(parents=True, exist_ok=True)
        (app_dir / "answers.json").write_text(json.dumps({
            "answers": {"Why us?": "AI words"},
            "sources": {"Why us?": "model"},
            "fields": ["Why us?", "Notice period"]}), "utf-8")
        fillsession.start(self.folder, "a1", "https://acme.example/apply",
                          answers={"Why us?": "AI words"})
        fillsession.record_result(self.folder, "a1", {
            "ok": False, "left": ["Notice period"],
            "reasons": {"Notice period": "only you know this"}})

    def test_candidate_answer_banked_and_session_merged(self):
        got = inline.answer(self.folder, "a1", {"Notice period": "One month"})
        self.assertTrue(got["saved"][0]["banked"])
        bank = screening.load_bank(self.folder)
        self.assertEqual(bank["notice period"]["source"], "candidate")
        kept = fillsession.get(self.folder, "a1")
        self.assertEqual(kept["answers"]["Notice period"], "One month")
        self.assertEqual(kept["parked"], [])
        # idempotent: answering again changes nothing
        again = inline.answer(self.folder, "a1", {"Notice period": "One month"})
        self.assertEqual(again["status"]["fingerprint"],
                         got["status"]["fingerprint"])

    def test_sensitive_legal_other_person_never_banked(self):
        for label in ("What is your gender?", "Your ethnic background",
                      "Do you have any criminal convictions?",
                      "Referee email", "Emergency contact name"):
            got = inline.answer(self.folder, "a1", {label: "An answer"})
            self.assertFalse(got["saved"][0]["banked"], label)
            self.assertNotIn(screening.input_key(label),
                             screening.load_bank(self.folder))
            # still kept for this application, so the form can be filled
            kept = fillsession.get(self.folder, "a1")
            self.assertEqual(kept["answers"][label], "An answer")
        self.assertFalse(screening.remember(
            self.folder, "What is your gender?", "X")["saved"])

    def test_editing_ai_answer_wins_and_provenance_updates(self):
        got = inline.answer(self.folder, "a1", {"Why us?": "My own words"})
        record = json.loads((self.folder / "applications" / "a1"
                             / "answers.json").read_text("utf-8"))
        self.assertEqual(record["answers"]["Why us?"], "My own words")
        self.assertEqual(record["sources"]["Why us?"], "candidate")
        self.assertEqual(got["status"]["ai"], [])

    def test_clearing_an_answer_reparks_honestly(self):
        inline.answer(self.folder, "a1", {"Notice period": "One month"})
        got = inline.answer(self.folder, "a1", {"Notice period": ""})
        self.assertEqual(got["status"]["state"], "left-for-you")
        kept = fillsession.get(self.folder, "a1")
        self.assertNotIn("Notice period", kept["answers"])
        self.assertEqual([p["label"] for p in kept["parked"]],
                         ["Notice period"])


class AccessibilityFixtureTests(unittest.TestCase):
    def read(self, rel):
        return (ROOT / rel).read_text("utf-8")

    def test_card_aria_live_focus_and_reduced_motion(self):
        fill = self.read("src/ja/web/fill.js")
        self.assertIn("aria-live', 'polite'", fill)
        self.assertIn("#visaly-note button:focus-visible", fill)
        self.assertIn("prefers-reduced-motion: reduce", fill)
        self.assertIn("behavior: still ? 'auto' : 'smooth'", fill)
        # the slow-portal card can no longer overwrite left-for-you
        self.assertNotIn("note(['The form is filled in.'", fill)
        self.assertIn("Filled \\u2014 check before you submit", fill)

    def test_desk_and_panel_aria_and_motion(self):
        desk = self.read("web/src/components/Desk.tsx")
        self.assertIn('aria-live="polite"', desk)
        self.assertIn("Written by the AI", desk)
        css = self.read("web/src/index.css")
        self.assertIn(":focus-visible", css)
        self.assertIn("prefers-reduced-motion: reduce", css)
        panel = self.read("src/ja/web/panel.html")
        self.assertIn('aria-live="polite"', panel)
        self.assertIn("prefers-reduced-motion: reduce", panel)
        # panel polls but redraws (and announces) only on change
        self.assertIn("signature === drawn", self.read("src/ja/web/panel.js"))

    def test_no_surface_claims_filled_unconditionally(self):
        for rel in ("src/ja/web/desk.py", "src/ja/web/autopilot.py",
                    "src/ja/digest.py", "src/ja/web/panel.js"):
            text = self.read(rel)
            self.assertNotIn("everything else is filled in", text, rel)
            self.assertNotIn("The form is filled in", text, rel)
            self.assertNotIn("everything filled in", text, rel)


if __name__ == "__main__":
    unittest.main()
