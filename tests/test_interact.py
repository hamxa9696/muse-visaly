"""Bit 21: human-shaped interaction, network resilience."""

import unittest

from ja import blocks, interact


class FakeControl:
    def __init__(self):
        self.calls = []

    def scroll_into_view_if_needed(self, timeout=None):
        self.calls.append("scroll")

    def hover(self, timeout=None):
        self.calls.append("hover")

    def focus(self, timeout=None):
        self.calls.append("focus")

    def click(self, timeout=None):
        self.calls.append("click")

    def fill(self, value, timeout=None):
        self.calls.append(("fill", value))

    def press_sequentially(self, value, delay=None, timeout=None):
        self.calls.append(("type", value, delay))


class FakeResponse:
    def __init__(self, status=200, headers=None):
        self.status = status
        self.headers = headers or {}


class FakePage:
    def __init__(self, script):
        self.script = list(script)
        self.url = "about:blank"
        self.visits = 0

    def goto(self, url, wait_until=None, timeout=None):
        self.visits += 1
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        self.url = url
        return step


class InteractionTest(unittest.TestCase):
    def test_click_scrolls_and_hovers_first(self):
        control = FakeControl()
        interact.natural_click(control)
        self.assertEqual(control.calls, ["scroll", "hover", "click"])

    def test_short_answer_typed_at_plausible_cadence(self):
        control = FakeControl()
        interact.type_value(control, "Alex Rivera")
        self.assertEqual(control.calls[:3], ["scroll", "hover", "focus"])
        self.assertIn(("fill", ""), control.calls)
        kind, value, delay = control.calls[-1]
        self.assertEqual((kind, value), ("type", "Alex Rivera"))
        self.assertTrue(5 <= delay <= 20)
        # total added typing time stays well under a second
        self.assertLess(len(value) * delay, 500)

    def test_long_essay_set_not_crawled(self):
        control = FakeControl()
        essay = "word " * 200
        interact.type_value(control, essay)
        self.assertEqual(control.calls[-1], ("fill", essay))
        self.assertIsNone(interact.typing_delay(essay))

    def test_quick_fields_stay_quick(self):
        for value in ("a@b.co", "+44 7700 900123", "2027-01-01", "42000"):
            delay = interact.typing_delay(value)
            self.assertLess(len(value) * delay, 600, value)

    def test_approach_best_effort_on_hidden_control(self):
        class Hidden(FakeControl):
            def scroll_into_view_if_needed(self, timeout=None):
                raise RuntimeError("hidden")

            def hover(self, timeout=None):
                raise RuntimeError("hidden")

        control = Hidden()
        interact.natural_click(control)  # click still happens
        self.assertEqual(control.calls, ["click"])


class NetworkTest(unittest.TestCase):
    def test_transient_retried_bounded_then_succeeds(self):
        page = FakePage([Exception("net::ERR_CONNECTION_RESET"),
                         FakeResponse(200)])
        slept = []
        response = interact.goto_resilient(
            page, "https://example.com/job", sleep=slept.append)
        self.assertEqual(response.status, 200)
        self.assertEqual(page.visits, 2)
        self.assertEqual(slept, [2.0])

    def test_transient_exhaustion_parks_plain_offline(self):
        page = FakePage([Exception("ERR_INTERNET_DISCONNECTED")] * 3)
        with self.assertRaises(ValueError) as caught:
            interact.goto_resilient(page, "https://example.com/job",
                                    sleep=lambda s: None)
        self.assertIn("NETWORK_PARK[offline]", str(caught.exception))
        self.assertIn("answers are kept", str(caught.exception))
        self.assertEqual(page.visits, 3)

    def test_dns_and_tls_park_without_retry(self):
        for message, kind in (("net::ERR_NAME_NOT_RESOLVED", "dns"),
                              ("net::ERR_CERT_AUTHORITY_INVALID", "tls")):
            page = FakePage([Exception(message)])
            with self.assertRaises(ValueError) as caught:
                interact.goto_resilient(page, "https://example.com/job",
                                        sleep=lambda s: None)
            self.assertIn(f"NETWORK_PARK[{kind}]", str(caught.exception))
            self.assertEqual(page.visits, 1)

    def test_retry_after_honoured_never_retried_through(self):
        page = FakePage([FakeResponse(429, {"Retry-After": "7200"})])
        with self.assertRaises(ValueError) as caught:
            interact.goto_resilient(page, "https://example.com/job",
                                    sleep=lambda s: None)
        self.assertIn("wait 7200 seconds", str(caught.exception))
        self.assertEqual(page.visits, 1)  # no retry through the limit
        # Bit 20 memory classifies it as a rate limit for spacing
        self.assertEqual(blocks.classify(str(caught.exception)), "rate_limit")

    def test_503_without_retry_after_also_stops(self):
        page = FakePage([FakeResponse(503)])
        with self.assertRaises(ValueError) as caught:
            interact.goto_resilient(page, "https://example.com/job",
                                    sleep=lambda s: None)
        self.assertIn("RATE_LIMITED", str(caught.exception))
        self.assertEqual(page.visits, 1)

    def test_backoff_bounded_and_retry_after_wins(self):
        self.assertEqual([interact.backoff_seconds(i) for i in (1, 2, 3, 9)],
                         [2.0, 4.0, 8.0, 30.0])
        self.assertEqual(interact.backoff_seconds(1, retry_after=3600), 3600)

    def test_retry_after_http_date(self):
        seconds = interact.retry_after_seconds(
            {"retry-after": "Wed, 01 Jan 2030 00:00:00 GMT"}, now=0)
        self.assertGreater(seconds, 0)
        self.assertIsNone(interact.retry_after_seconds({}))


if __name__ == "__main__":
    unittest.main()
