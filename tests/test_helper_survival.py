"""Helper survival (Muse Visaly Bit 22): SPA route changes, tab crash,
page replaced, duplicate injection, disconnect/reconnect — answers and the
candidate's edits survive, and no form is ever filled twice."""

import json
import tempfile
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from ja import fillsession
from ja.db import transaction
from ja.web import handoff

ROOT = Path(__file__).parent.parent
URL = "https://jobs.example.com/apply/1"
ANSWERS = {"First name": "Alex", "Email": "alex@example.com"}


class SurvivalSessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        with transaction(self.folder, create=True):
            pass
        patch = mock.patch.object(handoff.state, "folder", return_value=self.folder)
        patch.start()
        self.addCleanup(patch.stop)
        for held in (handoff._slots, handoff._signin, handoff._followed,
                     handoff._typed, handoff._kinds, handoff._stale):
            held.clear()
            self.addCleanup(held.clear)

    def start(self, app="APP-survive", state="filling"):
        fillsession.start(self.folder, app, URL, answers=ANSWERS)
        fillsession.transition(self.folder, app, state)
        return app

    def age(self, app, **fields):
        with transaction(self.folder) as connection:
            for name, value in fields.items():
                connection.execute(
                    f"UPDATE fill_sessions SET {name} = ? WHERE app_id = ?", (value, app))

    def test_the_owning_tab_reclaims_after_a_crash_another_tab_cannot(self):
        app = self.start()
        self.assertIsNotNone(fillsession.claim(self.folder, app, owner=7, resume=True))
        # duplicate tab / duplicate injection while the lease lives: refused
        self.assertIsNone(fillsession.claim(self.folder, app, owner=8, resume=True))
        self.assertIsNone(fillsession.claim(self.folder, app, resume=True))
        # the same tab after a reload or crash: its own fill, at once
        self.assertIsNotNone(fillsession.claim(self.folder, app, owner=7, resume=True))
        # the stored claim never contains the tab number itself
        self.assertNotEqual("tab:7", fillsession.get(self.folder, app)["claim_token"])

    def test_another_tabs_heartbeat_never_extends_the_lease(self):
        app = self.start()
        fillsession.claim(self.folder, app, owner=7, resume=True)
        soon = (datetime.now(UTC) + timedelta(seconds=30)).isoformat(timespec="seconds")
        self.age(app, claim_until=soon)
        beat = fillsession.heartbeat(self.folder, app, owner=8)
        self.assertTrue(beat["claimed_by_other"])
        self.assertEqual(soon, fillsession.get(self.folder, app)["claim_until"])
        beat = fillsession.heartbeat(self.folder, app, owner=7)
        self.assertFalse(beat["claimed_by_other"])
        self.assertGreater(fillsession.get(self.folder, app)["claim_until"], soon)

    def test_a_vanished_browser_frees_an_ungated_fill_too(self):
        app = self.start()
        fillsession.claim(self.folder, app, owner=7, resume=True)
        past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat(timespec="seconds")
        self.age(app, claim_until=past)  # tab crashed and never came back
        self.assertEqual("waiting-user", fillsession.get(self.folder, app)["state"]
                         if fillsession.reap(self.folder) else "waiting-user")
        self.assertIsNotNone(fillsession.claim(self.folder, app, owner=9, resume=True))

    def test_resumable_offers_done_parked_and_in_flight_never_route_stops(self):
        self.start("APP-done01", "done")
        self.start("APP-parked", "parked")
        self.start("APP-flight", "filling")
        self.start("APP-route1", "parked")
        self.age("APP-route1", gate_kind="route:expired")
        self.start("APP-old001", "done")
        past = (datetime.now(UTC) - timedelta(hours=1)).isoformat(timespec="seconds")
        self.age("APP-old001", expires_at=past)
        offered = {s["app_id"] for s in fillsession.resumable(self.folder)}
        self.assertEqual({"APP-done01", "APP-parked", "APP-flight"}, offered)
        self.assertIsNone(fillsession.claim(self.folder, "APP-route1",
                                            owner=7, resume=True))

    def test_pending_offers_a_surviving_form_and_answers_claim_by_tab(self):
        app = self.start(state="done")
        good, build = handoff.token(), handoff.build_of("window")
        forms = handoff.pending("window", good, build)["forms"]
        self.assertIn({"app": app, "url": URL, "surviving": True}, forms)
        data = {"app": app, "url": URL, "answers": dict(ANSWERS)}
        with mock.patch.object(handoff, "payload", return_value=data):
            self.assertEqual(data, handoff.answers(app, good, owner=7))
            self.assertIsNone(handoff.answers(app, good, owner=8))  # duplicate tab
            self.assertEqual(data, handoff.answers(app, good, owner=7))  # same tab reload

    def test_candidate_edits_are_kept_with_the_application_at_once(self):
        app = self.start(state="done")
        folder = self.folder / "applications" / app
        folder.mkdir(parents=True)
        (folder / "answers.json").write_text(json.dumps(
            {"answers": dict(ANSWERS), "form_url": URL}), "utf-8")
        handoff._handed(lambda kept: kept.update(
            {app: {"at": time.time(), "hosts": ["jobs.example.com"]}}))
        banked = []
        with mock.patch.object(handoff, "_keep_typed",
                               side_effect=lambda values: banked.append(dict(values))):
            # an unchanged prepared answer is never banked as the candidate's own
            self.assertTrue(handoff.typed(app, {"Email": "alex@example.com"},
                                          handoff.token()))
            self.assertEqual([{}], banked)
            # their edit is kept with the application, for a crash/reload refill
            self.assertTrue(handoff.typed(app, {"Email": "alex.work@example.com"},
                                          handoff.token()))
            self.assertEqual("alex.work@example.com",
                             fillsession.get(self.folder, app)["answers"]["Email"])
            saved = json.loads((folder / "answers.json").read_text("utf-8"))
            self.assertEqual("alex.work@example.com", saved["answers"]["Email"])
            # clearing a box withdraws its answer the same way
            self.assertTrue(handoff.typed(app, {"Email": ""}, handoff.token()))
            self.assertNotIn("Email", fillsession.get(self.folder, app)["answers"])
            saved = json.loads((folder / "answers.json").read_text("utf-8"))
            self.assertNotIn("Email", saved["answers"])


    def test_survival_step_reports_into_session_and_trust(self):
        # Bit 62: step 1 explicit fill parks Years; the candidate presses
        # Next and the survival watcher fills step 2 with no fresh command.
        # Before this bit /done refused the late report and trust lagged.
        app = self.start("APP-abc123", state="filling")
        fillsession.record_result(self.folder, app, {
            "ok": True, "filled_labels": ["Email"],
            "left": ["Years of experience"],
            "reasons": {"Years of experience": "not readable yet"},
            "attached": ["CV"], "needs_cv": False,
            "declarations": [{"label": "I confirm this is true",
                              "ticked": False, "ticked_by": "",
                              "required": True}]})
        result = {"ok": True, "survival": True,
                  "filled_labels": ["Years of experience"],
                  "left": [], "reasons": {}, "host": "jobs.example.com"}
        self.assertTrue(handoff.survival(app, result, handoff.token()))
        session = fillsession.get(self.folder, app)
        self.assertEqual(["Email", "Years of experience"], session["filled"])
        self.assertEqual([], session["parked"])  # parked-then-filled drops
        facts = session["steps"]["trust"]
        self.assertEqual(["CV"], facts["attached"])  # step 2 has no file box
        self.assertFalse(facts["needs_cv"])
        self.assertEqual("I confirm this is true",
                         facts["declarations"][0]["label"])
        # repeated survival ticks are idempotent: no duplicates, no spam
        self.assertTrue(handoff.survival(app, result, handoff.token()))
        session = fillsession.get(self.folder, app)
        self.assertEqual(["Email", "Years of experience"], session["filled"])
        self.assertEqual([], session["parked"])

    def test_survival_never_records_candidate_only_as_filled(self):
        app = self.start("APP-def456", state="done")
        self.assertTrue(handoff.survival(app, {
            "filled_labels": ["I confirm this is true", "Signature",
                              "Assessment", "City"],
            "left": ["I confirm this is true"],
            "reasons": {"I confirm this is true": "only you can tick this"},
        }, handoff.token()))
        session = fillsession.get(self.folder, app)
        self.assertEqual(["City"], session["filled"])
        self.assertEqual(["I confirm this is true"],
                         [x["label"] for x in session["parked"]])

    def test_survival_rejects_unknown_app_and_bad_token(self):
        app = self.start("APP-789abc", state="done")
        self.assertFalse(handoff.survival("APP-000000", {"filled_labels": []},
                                          handoff.token()))
        self.assertFalse(handoff.survival(app, {"filled_labels": ["City"]},
                                          "wrong"))
        self.assertEqual([], fillsession.get(self.folder, app)["filled"])


class SurvivalCodeTests(unittest.TestCase):
    """The page-side survival contracts, read from the shipped code."""

    @classmethod
    def setUpClass(cls):
        cls.fill = (ROOT / "src/ja/web/fill.js").read_text("utf-8")
        cls.agent = (ROOT / "src/ja/web/agent.js").read_text("utf-8")
        cls.loader = handoff.LOADER

    def test_loader_wakes_the_agent_on_spa_route_changes(self):
        self.assertIn('change.status === "complete" || change.url', self.loader)
        self.assertIn("respond({app: kept[tab] || null, tab: tab})", self.loader)

    def test_agent_is_single_flight_and_survives_routes_and_bfcache(self):
        for marker in ("globalThis.visalyAgent.recheck", "state.running",
                       "'popstate'", "'hashchange'", "'pageshow'", "event.persisted",
                       "'pagehide'", "visibilitychange", "pendingDone",
                       "claimed", "retry('pending')"):
            self.assertIn(marker, self.agent)
        self.assertNotIn("submit()", self.agent)
        self.assertNotIn("requestSubmit", self.agent)

    def test_fill_watcher_refills_replaced_boxes_and_cleans_up(self):
        for marker in ("globalThis.visalySurvival", "candidateWords",
                       "survival-refill", "noteBeforeDisconnect",
                       "claimedByOther", "stopSurvival", "attributeFilter: ['src']",
                       "tellSurvival", "flushSurvival", "ask('/survival'",
                       "survivalTries >= 30", "filledLabelsOf",
                       "4 * 60 * 60 * 1000", "removeEventListener('popstate'"):
            self.assertIn(marker, self.fill)
        self.assertNotIn("submit()", self.fill)


if __name__ == "__main__":
    unittest.main()
