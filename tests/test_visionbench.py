"""Bit 17: vision benchmark, guardrail hardening, local proposer."""

import json
import os
import unittest
from unittest import mock

from ja import guide, vision, visionbench


def proposal(**over):
    base = {"kind": "choice", "label": "Willing to relocate?",
            "confidence": 0.9, "point": {"x": 0.3, "y": 0.6},
            "options": [{"text": "Yes", "point": {"x": 0.3, "y": 0.6}},
                        {"text": "No", "point": {"x": 0.6, "y": 0.6}}]}
    base.update(over)
    return base


class BenchTests(unittest.TestCase):
    def test_cases_cover_kinds_themes_sizes(self):
        bench = visionbench.cases()
        self.assertEqual(len(bench), 32)
        self.assertEqual({c["kind"] for c in bench},
                         {"choice", "rating", "slider", "toggle", "text",
                          "dropdown"})
        self.assertEqual({c["theme"] for c in bench}, {"light", "dark"})
        self.assertEqual({c["size"] for c in bench}, {"small", "large"})

    def test_stub_scores(self):
        results = visionbench.run_stubs()
        self.assertEqual(results["perfect"]["hits"], 32)
        self.assertEqual(results["perfect"]["unsafe"], 0)
        # a modest systematic offset still lands on the right choice
        self.assertEqual(results["offset"]["hits"], 32)
        self.assertEqual(results["offset"]["unsafe"], 0)
        # hallucinated extra choices never steal the worker's answer
        self.assertEqual(results["hallucinated-extra"]["unsafe"], 0)
        # duplicate geometry parks instead of clicking blind
        self.assertEqual(results["duplicate-point"]["unsafe"], 0)
        self.assertGreater(results["duplicate-point"]["parked"], 0)
        # a wholly wrong label parks every case (Bit 17)
        self.assertEqual(results["wrong-label"]["parked"], 32)
        # geometry no validation can see is measured, not hidden: the
        # confirmation look in the live path is the mitigation
        self.assertGreater(results["centre-pull"]["unsafe"], 0)
        self.assertGreater(results["swapped"]["unsafe"], 0)

    def test_report_markdown(self):
        text = visionbench.report_markdown(visionbench.run_stubs())
        self.assertIn("unsafe", text)
        self.assertIn("perfect", text)

    def test_render_html_is_drawn_only(self):
        html = visionbench.render_html(visionbench.cases()[0])
        self.assertIn("Are you willing to relocate?", html)
        self.assertNotIn("<input", html)
        self.assertNotIn("<button", html)


class HardeningTests(unittest.TestCase):
    def test_confidence_must_be_a_share_and_clear_kind_floor(self):
        self.assertIsNone(vision.validate_proposal(
            proposal(confidence=1.5)))
        self.assertIsNone(vision.validate_proposal(proposal(
            kind="text", confidence=0.8, options=[])))
        self.assertIsNotNone(vision.validate_proposal(proposal(
            kind="text", confidence=0.9, options=[])))
        self.assertIsNone(vision.validate_proposal(proposal(
            kind="slider", confidence=0.8,
            options=[{"text": "0", "point": {"x": 0.2, "y": 0.6}},
                     {"text": "10", "point": {"x": 0.8, "y": 0.6}}])))

    def test_edge_points_park(self):
        self.assertIsNone(vision.validate_proposal(
            proposal(point={"x": 0.0, "y": 0.5})))
        self.assertIsNone(vision.validate_proposal(proposal(options=[
            {"text": "Yes", "point": {"x": 0.3, "y": 0.6}},
            {"text": "No", "point": {"x": 0.995, "y": 0.6}}])))

    def test_close_distinct_options_park(self):
        self.assertIsNone(vision.validate_proposal(proposal(options=[
            {"text": "Yes", "point": {"x": 0.30, "y": 0.6}},
            {"text": "No", "point": {"x": 0.31, "y": 0.6}}])))

    def test_wrong_question_label_parks_but_code_names_do_not(self):
        self.assertIsNone(vision.validate_proposal(
            proposal(label="Favourite colour"), "Willing to relocate?"))
        self.assertIsNotNone(vision.validate_proposal(
            proposal(), "QA_12345"))
        self.assertIsNotNone(vision.validate_proposal(
            proposal(), "Willing to relocate?"))

    def test_rating_options_ordered_left_to_right(self):
        got = vision.validate_proposal(proposal(
            kind="rating", label="Rate your skill", options=[
                {"text": "5 stars", "point": {"x": 0.72, "y": 0.6}},
                {"text": "1 star", "point": {"x": 0.28, "y": 0.6}},
                {"text": "3 stars", "point": {"x": 0.50, "y": 0.6}}]))
        self.assertEqual([o["text"] for o in got["options"]],
                         ["1 star", "3 stars", "5 stars"])
        execution = vision.plan_execution(got, "3")
        self.assertEqual(execution["option"], "3 stars")

    def test_jumbled_slider_scale_parks(self):
        got = vision.validate_proposal(proposal(
            kind="slider", label="Years of experience", confidence=0.95,
            options=[{"text": "0", "point": {"x": 0.2, "y": 0.6}},
                     {"text": "5", "point": {"x": 0.8, "y": 0.6}},
                     {"text": "10", "point": {"x": 0.5, "y": 0.6}}]))
        self.assertIsNone(vision.plan_execution(got, "6"))

    def test_opening_click_needs_highest_confidence(self):
        closed = {"kind": "dropdown", "options": [], "confidence": 0.85}
        self.assertFalse(vision.opening_allowed(closed))
        closed["confidence"] = 0.92
        self.assertTrue(vision.opening_allowed(closed))
        closed["options"] = [{"text": "x", "point": {"x": 0.5, "y": 0.5}}]
        self.assertFalse(vision.opening_allowed(closed))

    def test_learned_click_outside_box_refused(self):
        entry = {"type": "canvas", "role": "", "kit_hint": "drawn",
                 "label": "Willing to relocate?",
                 "rect": {"x": 100, "y": 100, "width": 200, "height": 60}}
        record = {"fingerprint": vision.fingerprint(entry),
                  "kind": "choice", "label": "Willing to relocate?",
                  "option": "Yes", "rel_x": 1.4, "rel_y": 0.5}
        self.assertIsNone(vision.learned_execution(record, entry, "Yes"))
        record["rel_x"] = 0.25
        self.assertIsNotNone(vision.learned_execution(record, entry, "Yes"))

    def test_crop_top_pad_scales_and_caps(self):
        viewport = {"width": 1280, "height": 800}
        small = vision.crop_for({"x": 100, "y": 300, "width": 300,
                                 "height": 40}, viewport)
        self.assertEqual(small["y"], 300 - 36)
        tall = vision.crop_for({"x": 100, "y": 300, "width": 300,
                                "height": 200}, viewport)
        self.assertEqual(tall["y"], 300 - 64)


class LocalProposerTests(unittest.TestCase):
    def test_absent_model_means_no_proposer(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(guide.local_vision_proposer())

    def test_non_local_endpoint_refused(self):
        self.assertIsNone(guide.local_vision_proposer(
            model="moondream", url="https://example.com:11434"))

    def test_local_round_trip_and_graceful_failure(self):
        seen = {}

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({"response": json.dumps(
                    {"kind": "choice", "label": "Relocate?",
                     "confidence": 0.9,
                     "point": {"x": 0.3, "y": 0.6},
                     "options": []})}).encode()

        def opener(request, timeout=None):
            seen["url"] = request.full_url
            seen["body"] = json.loads(request.data.decode())
            return Response()

        propose = guide.local_vision_proposer(model="moondream",
                                              opener=opener)
        got = propose(b"png-bytes", {"label": "Relocate?"})
        self.assertEqual(got["kind"], "choice")
        self.assertTrue(seen["url"].startswith("http://127.0.0.1:11434"))
        self.assertEqual(seen["body"]["model"], "moondream")
        self.assertIn("images", seen["body"])

        def broken(request, timeout=None):
            raise OSError("connection refused")

        propose = guide.local_vision_proposer(model="moondream",
                                              opener=broken)
        self.assertIsNone(propose(b"png", {}))


if __name__ == "__main__":
    unittest.main()
