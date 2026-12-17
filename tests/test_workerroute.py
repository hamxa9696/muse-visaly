"""Bit 19: helper-first routing, pacing, profile hygiene."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from ja import workerroute


class WorkerRouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def policy(self, worker):
        (self.folder / "policy.json").write_text(
            json.dumps({"submission": {"mode": "review"}, "worker": worker}), "utf-8")

    def test_helper_first_when_browser_here(self):
        seen = self.folder / "chrome-helper.seen"
        seen.write_text("x", "utf-8")
        decision = workerroute.decide(self.folder, "https://jobs.example.com/apply")
        self.assertEqual(decision["route"], "helper")
        self.assertIn("your own session", decision["reason"])

    def test_walker_fallback_recorded_reason(self):
        decision = workerroute.decide(self.folder, "https://jobs.example.com/apply",
                                      helper=False)
        self.assertEqual(decision["route"], "walker")
        self.assertIn("automatic browser", decision["reason"])

    def test_stale_helper_is_not_available(self):
        seen = self.folder / "chrome-helper.seen"
        seen.write_text("x", "utf-8")
        old = time.time() - workerroute.HELPER_FRESH - 60
        os.utime(seen, (old, old))
        self.assertFalse(workerroute.helper_available(self.folder))

    def test_blocked_host_helper_only_even_with_walker_override(self):
        self.policy({"route": "walker"})
        workerroute.note_warning(self.folder, "https://jobs.example.com/x",
                                 blocked=True, now=1000.0)
        decision = workerroute.decide(self.folder, "https://jobs.example.com/y",
                                      helper=False, now=2000.0)
        self.assertEqual(decision["route"], "parked")
        self.assertIn("your own browser", decision["reason"])

    def test_candidate_overrides(self):
        self.policy({"route": "helper-only"})
        self.assertEqual(workerroute.decide(
            self.folder, "https://a.example/", helper=False)["route"], "helper")
        self.policy({"route": "walker", "min_spacing_seconds": 99999})
        self.assertEqual(workerroute.decide(
            self.folder, "https://a.example/", helper=True)["route"], "walker")
        self.assertEqual(workerroute.settings(self.folder)["min_spacing_seconds"],
                         workerroute.MAX_SPACING)

    def test_pacing_spacing_and_one_in_flight(self):
        self.policy({"min_spacing_seconds": 90})
        url = "https://jobs.example.com/apply"
        self.assertEqual(workerroute.claim(self.folder, url, now=1000.0), 0)
        self.assertGreater(workerroute.claim(self.folder, url, now=1010.0), 0)
        workerroute.release(self.folder, url, now=1020.0)
        self.assertEqual(workerroute.due_in(self.folder, url, now=1050.0), 40)
        self.assertEqual(workerroute.claim(self.folder, url, now=1091.0), 0)

    def test_other_host_not_paced(self):
        workerroute.claim(self.folder, "https://a.example/", now=1000.0)
        self.assertEqual(workerroute.claim(self.folder, "https://b.example/",
                                           now=1001.0), 0)

    def test_backoff_exponential_and_block_trait(self):
        url = "https://jobs.example.com/apply"
        first = workerroute.note_warning(self.folder, url, now=1000.0)
        second = workerroute.note_warning(self.folder, url, now=1000.0)
        self.assertEqual(second, first * 2)
        self.assertGreater(workerroute.due_in(self.folder, url, now=1000.0), 0)
        workerroute.note_warning(self.folder, url, blocked=True, now=1000.0)
        self.assertTrue(workerroute.walker_blocked(self.folder, url, now=2000.0))

    def test_queue_fairness_due_and_idle_first(self):
        self.policy({"min_spacing_seconds": 90})
        workerroute.claim(self.folder, "https://busy.example/", now=1000.0)
        workerroute.release(self.folder, "https://busy.example/", now=1001.0)
        items = [{"id": "busy", "url": "https://busy.example/"},
                 {"id": "fresh", "url": "https://fresh.example/"}]
        ordered = workerroute.order_ready(self.folder, items, now=1010.0)
        self.assertEqual([i["id"] for i in ordered], ["fresh", "busy"])

    def test_profile_options_from_candidate_settings(self):
        self.policy({"locale": "de-DE", "timezone": "Europe/Berlin"})
        self.assertEqual(workerroute.profile_options(self.folder),
                         {"locale": "de-DE", "timezone_id": "Europe/Berlin"})

    def test_summary_hosts_and_waits_only(self):
        workerroute.note_warning(self.folder, "https://jobs.example.com/apply",
                                 now=time.time())
        summary = workerroute.summary(self.folder)
        self.assertEqual(summary["waiting"][0]["host"], "jobs.example.com")
        self.assertNotIn("apply", json.dumps(summary))


if __name__ == "__main__":
    unittest.main()
