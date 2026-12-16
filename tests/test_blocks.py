"""Bit 20: block taxonomy, per-host memory, official-route preference."""

import tempfile
import unittest
from pathlib import Path

from ja import applylinks, blocks, workerroute

DAY = 86400


class ClassifyTests(unittest.TestCase):
    def test_each_block_kind_from_words(self):
        cases = {
            "firewall": "Access is temporarily restricted. You triggered a "
                        "security action.",
            "robot_check": "Verify you are human to continue.",
            "account_restricted": "Your account has been restricted.",
            "geo": "This job is not available in your country.",
            "rate_limit": "Too many requests. Please wait before trying again.",
            "slow_down": "Unusual traffic from your network. Pardon our "
                         "interruption.",
        }
        for kind, text in cases.items():
            self.assertEqual(blocks.classify(text, field_count=0), kind, text)

    def test_status_and_retry_after(self):
        self.assertEqual(blocks.classify(status=429), "rate_limit")
        self.assertEqual(blocks.classify(status=403, field_count=0), "firewall")
        self.assertEqual(blocks.classify(status=403, field_count=9), "")
        self.assertEqual(blocks.retry_after_seconds({"Retry-After": "120"}), 120)
        self.assertEqual(
            blocks.retry_after_seconds(
                {"retry-after": "Wed, 01 Jan 2031 00:00:00 GMT"}, now=0),
            blocks.MAX_DELAY)

    def test_redirect_and_login_loops_and_empty(self):
        loop = ["https://a.example/x", "https://a.example/y"] * 3
        self.assertEqual(blocks.classify(redirects=loop), "redirect_loop")
        self.assertEqual(blocks.classify(login_repeats=3), "login_loop")
        self.assertEqual(
            blocks.classify("Welcome to our company page", field_count=0),
            "empty_form")

    def test_working_form_beside_security_words_is_not_a_block(self):
        self.assertEqual(
            blocks.classify("Access denied for bots. Apply now.",
                            field_count=12), "")

    def test_open_page_is_no_block(self):
        self.assertEqual(blocks.classify("Apply for this job", field_count=8), "")


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.url = "https://jobs.example.com/apply/1"

    def tearDown(self):
        self.tmp.cleanup()

    def test_strategy_per_kind_and_plain_words(self):
        noted = blocks.note_block(self.folder, self.url, "rate_limit", now=1000.0)
        self.assertEqual(noted["strategy"], "longer-spacing")
        self.assertIn("slow down", noted["plain"])
        state = blocks.strategy_for(self.folder, self.url, now=1000.0)
        self.assertEqual(state["strategy"], "longer-spacing")
        self.assertGreater(state["wait_seconds"], 0)

    def test_repeat_soft_block_escalates_to_helper_only(self):
        blocks.note_block(self.folder, self.url, "slow_down", now=1000.0)
        blocks.note_block(self.folder, self.url, "slow_down", now=2000.0)
        self.assertEqual(
            blocks.strategy_for(self.folder, self.url, now=2000.0)["strategy"],
            "helper-only")
        decision = workerroute.decide(self.folder, self.url, helper=False,
                                      now=2000.0)
        self.assertEqual(decision["route"], "parked")

    def test_retry_after_honoured_and_spacing_grows(self):
        first = blocks.note_block(self.folder, self.url, "rate_limit",
                                  headers={"Retry-After": "7200"}, now=1000.0)
        self.assertEqual(first["wait_seconds"], 7200)
        second = blocks.note_block(self.folder, self.url, "rate_limit", now=1000.0)
        self.assertGreater(second["wait_seconds"], 900)
        self.assertGreater(workerroute.due_in(self.folder, self.url, now=1000.0), 0)

    def test_hard_block_parks_and_never_retries_same_way(self):
        blocks.note_block(self.folder, self.url, "account_restricted", now=1000.0)
        decision = workerroute.decide(self.folder, self.url, helper=True,
                                      now=1000.0)
        self.assertEqual(decision["route"], "parked")
        self.assertIn("restricted your account", decision["reason"])

    def test_success_clears_soft_and_eases_hard(self):
        blocks.note_block(self.folder, self.url, "rate_limit", now=1000.0)
        blocks.note_success(self.folder, self.url, now=1100.0)
        self.assertEqual(
            blocks.strategy_for(self.folder, self.url, now=1100.0)["strategy"], "")
        blocks.note_block(self.folder, self.url, "firewall", now=2000.0)
        blocks.note_success(self.folder, self.url, route="helper", now=2100.0)
        self.assertEqual(
            blocks.strategy_for(self.folder, self.url, now=2100.0)["strategy"],
            "helper-only")
        blocks.note_success(self.folder, self.url, route="helper", now=2200.0)
        self.assertEqual(
            blocks.strategy_for(self.folder, self.url, now=2200.0)["strategy"], "")

    def test_memory_decays_with_time(self):
        blocks.note_block(self.folder, self.url, "rate_limit", now=1000.0)
        later = 1000.0 + 31 * DAY
        self.assertEqual(
            blocks.strategy_for(self.folder, self.url, now=later)["strategy"], "")
        blocks.note_block(self.folder, self.url, "firewall", now=1000.0)
        self.assertEqual(
            blocks.strategy_for(self.folder, self.url,
                                now=1000.0 + 91 * DAY)["strategy"], "")

    def test_memory_holds_hosts_and_kinds_only(self):
        blocks.note_block(self.folder, self.url + "?token=secret", "firewall",
                          now=1000.0)
        raw = (self.folder / "block-memory.json").read_text("utf-8")
        self.assertNotIn("secret", raw)
        self.assertNotIn("apply/1", raw)
        summary = blocks.summary(self.folder, now=1000.0)
        self.assertEqual(summary[0]["host"], "jobs.example.com")
        self.assertEqual(summary[0]["strategy"], "helper-only")


class OfficialRouteTests(unittest.TestCase):
    LINKS = [
        {"href": "https://boards.greenhouse.io/northwind/jobs/123",
         "text": "Apply on Greenhouse — Senior Engineer at Northwind"},
        {"href": "https://jobs.lever.co/otherco/senior-engineer",
         "text": "Senior Engineer at Otherco"},
        {"href": "https://boards.greenhouse.io/northwind/jobs/999",
         "text": "Product Manager at Northwind"},
        {"href": "https://www.indeed.com/viewjob?jk=1",
         "text": "Senior Engineer at Northwind"},
    ]

    def test_matching_employer_and_title_switches(self):
        got = applylinks.official_route(
            "https://www.indeed.com/viewjob?jk=1", self.LINKS,
            title="Senior Engineer", employer="Northwind")
        self.assertIsNotNone(got)
        self.assertEqual(got["ats"], "Greenhouse")
        self.assertIn("employer's own Greenhouse page", got["plain"])

    def test_wrong_employer_or_role_refused(self):
        self.assertIsNone(blocks.detect_official(
            [self.LINKS[1]], title="Senior Engineer", employer="Northwind"))
        self.assertIsNone(blocks.detect_official(
            [self.LINKS[2]], title="Senior Engineer", employer="Northwind"))
        self.assertIsNone(blocks.detect_official(
            self.LINKS, title="", employer="Northwind"))

    def test_already_on_ats_stays_unless_blocked(self):
        current = "https://boards.greenhouse.io/northwind/jobs/123"
        self.assertIsNone(blocks.prefer_official(
            current, self.LINKS, title="Senior Engineer", employer="Northwind"))
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            blocks.note_block(folder, current, "empty_form", now=1000.0)
            got = blocks.prefer_official(
                current, self.LINKS, title="Senior Engineer",
                employer="Northwind", folder=folder, now=1000.0)
            # the current page is not its own official route; the Lever
            # link is another employer, so nothing qualifies
            self.assertIsNone(got)

    def test_board_page_prefers_official(self):
        got = blocks.prefer_official(
            "https://www.linkedin.com/jobs/view/1", self.LINKS,
            title="Senior Engineer", employer="Northwind Ltd")
        self.assertEqual(got["host"], "boards.greenhouse.io")


if __name__ == "__main__":
    unittest.main()
