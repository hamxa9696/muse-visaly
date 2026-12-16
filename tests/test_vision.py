"""Bit 8: vision rescue for the leftovers.

Unit tests prove the guardrails (only ledger leftovers, never signature /
robot / sign-in / sensitive, confidence and answer-matching discipline,
crop geometry, fingerprint learning, screenshot never persisted). Browser
tests run the real walker against div-soup and canvas fixtures with a
deterministic stub proposer — no network, no model — proving execute +
verify, hallucination parks with nothing sent, and a learned kit is
operated next time without vision at all.
"""

import hashlib
import json
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja import forms, guide, hosts, ledger, vision
from ja.render import chromium_override


def entry(label, code="unread", required=True, **more):
    base = {"label": label, "disposition": "parked", "reason_code": code,
            "required": required, "question": True, "type": "div", "role": "",
            "kit_hint": "div::yn-pills",
            "rect": {"x": 100, "y": 200, "width": 300, "height": 60}}
    base.update(more)
    return base


def proposal(**more):
    base = {"kind": "choice", "label": "Are you willing to relocate?",
            "confidence": 0.9, "point": {"x": 0.5, "y": 0.5},
            "options": [{"text": "Yes", "point": {"x": 0.3, "y": 0.6}},
                        {"text": "No", "point": {"x": 0.7, "y": 0.6}}]}
    base.update(more)
    return base


class LeftoverSelectionTests(unittest.TestCase):
    def test_only_unread_leftovers_are_rescuable(self):
        got = vision.leftovers({"entries": [
            entry("Relocate?"),
            entry("Signature", code="signature", signature=True),
            entry("I am not a robot", code="uninspectable",
                  disposition="uninspectable"),
            entry("Gender", code="unread"),
            entry("Referee email", code="unread"),
            entry("Password", code="unread"),
            entry("Known question", code="no_answer"),
            entry("Trap", code="unread", honeypot=True),
            entry("Tiny", code="unread",
                  rect={"x": 0, "y": 0, "width": 4, "height": 4}),
            entry("Drawn box", code="uninspectable",
                  disposition="uninspectable"),
        ]})
        self.assertEqual([e["label"] for e in got], ["Relocate?", "Drawn box"])

    def test_required_first_and_bounded(self):
        entries = [entry(f"Optional {n}", required=False) for n in range(3)]
        entries.append(entry("Required one"))
        got = vision.leftovers({"entries": entries})
        self.assertEqual(len(got), vision.MAX_RESCUES_PER_STEP)
        self.assertEqual(got[0]["label"], "Required one")

    def test_verified_drawn_box_counts_filled_but_signature_never(self):
        inventories = {"dom": [
            {"id": "c1", "label": "Rate your skill", "type": "canvas",
             "required": True, "question": True, "expected": ["dom"],
             "uninspectable": "cannot look inside this drawn box"},
            {"id": "s1", "label": "Signature", "type": "canvas",
             "required": True, "question": True, "expected": ["dom"],
             "signature": True}]}
        got = ledger.reconcile(inventories, {"Rate your skill": "verified",
                                             "Signature": "verified"})
        by_label = {e["label"]: e["disposition"] for e in got["entries"]}
        self.assertEqual(by_label["Rate your skill"], "filled")
        self.assertEqual(by_label["Signature"], "parked")

    def test_ledger_reasons_say_needs_your_eyes(self):
        self.assertIn("needs your eyes", ledger.REASONS["unread"])


class ProposalTests(unittest.TestCase):
    def test_valid_proposal_passes(self):
        self.assertIsNotNone(vision.validate_proposal(proposal()))

    def test_low_confidence_unknown_and_never_labels_park(self):
        self.assertIsNone(vision.validate_proposal(proposal(confidence=0.5)))
        self.assertIsNone(vision.validate_proposal(proposal(kind="unknown")))
        self.assertIsNone(vision.validate_proposal(
            proposal(label="Sign here")))
        self.assertIsNone(vision.validate_proposal(
            proposal(label="Enter the verification code")))
        self.assertIsNone(vision.validate_proposal(
            proposal(point={"x": 1.4, "y": 0.5})))
        self.assertIsNone(vision.validate_proposal(proposal(options=[])))
        self.assertIsNone(vision.validate_proposal("not a dict"))
        self.assertIsNone(vision.validate_proposal(None))

    def test_answer_matching_never_guesses(self):
        good = vision.validate_proposal(proposal())
        plan = vision.plan_execution(good, "Yes")
        self.assertEqual(plan["option"], "Yes")
        self.assertIsNone(vision.plan_execution(good, "Maybe"))
        self.assertIsNone(vision.plan_execution(good, ""))
        self.assertIsNone(vision.plan_execution(good, None))
        ambiguous = vision.validate_proposal(proposal(options=[
            {"text": "Yes", "point": {"x": 0.2, "y": 0.5}},
            {"text": "Yes please", "point": {"x": 0.8, "y": 0.5}}]))
        self.assertIsNone(vision.plan_execution(ambiguous, "Yes"))

    def test_rating_slider_toggle_text(self):
        rating = vision.validate_proposal(proposal(
            kind="rating", label="Rate your skill",
            options=[{"text": str(n), "point": {"x": n / 6, "y": 0.5}}
                     for n in range(1, 6)]))
        self.assertEqual(vision.plan_execution(rating, "4")["option"], "4")
        slider = vision.validate_proposal(proposal(
            kind="slider", label="Years of experience",
            options=[{"text": "0", "point": {"x": 0.1, "y": 0.5}},
                     {"text": "10", "point": {"x": 0.9, "y": 0.5}}]))
        plan = vision.plan_execution(slider, "5")
        self.assertAlmostEqual(plan["point"]["x"], 0.5)
        self.assertIsNone(vision.plan_execution(slider, "99"))
        toggle = vision.validate_proposal(proposal(
            kind="toggle", label="Willing to travel", options=[]))
        self.assertIsNotNone(vision.plan_execution(toggle, "yes"))
        self.assertIsNone(vision.plan_execution(toggle, "no"))
        text = vision.validate_proposal(proposal(
            kind="text", label="Current city", options=[]))
        self.assertEqual(vision.plan_execution(text, "Leeds")["text"], "Leeds")


class GeometryAndLearningTests(unittest.TestCase):
    def test_crop_clamps_and_rejects_offscreen(self):
        viewport = {"width": 1000, "height": 800}
        crop = vision.crop_for({"x": 100, "y": 200, "width": 300, "height": 60},
                               viewport)
        self.assertEqual(crop, {"x": 76, "y": 146, "width": 348, "height": 138})
        self.assertIsNone(vision.crop_for(
            {"x": 100, "y": 900, "width": 300, "height": 60}, viewport))
        self.assertIsNone(vision.crop_for(None, viewport))

    def test_fingerprint_ignores_words_but_not_structure(self):
        one = entry("Relocate?")
        two = entry("Completely different words")
        self.assertEqual(vision.fingerprint(one), vision.fingerprint(two))
        other = entry("Relocate?", kit_hint="canvas::star-rating")
        self.assertNotEqual(vision.fingerprint(one), vision.fingerprint(other))

    def test_learned_kit_operates_only_for_the_same_answer(self):
        crop = {"x": 76, "y": 136, "width": 348, "height": 148}
        good = vision.validate_proposal(proposal())
        plan = vision.plan_execution(good, "Yes")
        record = vision.learned_entry(entry("Yes No"), good, plan, crop)
        self.assertNotIn("Yes", json.dumps(
            {k: v for k, v in record.items() if k != "option"}))
        moved = entry("Yes No", rect={"x": 400, "y": 300, "width": 300,
                                      "height": 60})
        execution = vision.learned_execution(record, moved, "Yes")
        self.assertIsNotNone(execution)
        # the click lands at the same share of the moved control
        self.assertAlmostEqual(
            (execution["page_point"]["x"] - 400) / 300, record["rel_x"], places=3)
        self.assertIsNone(vision.learned_execution(record, moved, "No"))
        self.assertIsNone(vision.learned_execution(record, entry(
            "Yes No", kit_hint="canvas::other"), "Yes"))


class ProposerTests(unittest.TestCase):
    def test_no_writer_no_vision(self):
        self.assertIsNone(guide.vision_proposer(None))
        self.assertIsNone(guide.vision_proposer(hosts.SESSION))

    def test_proposer_sends_crop_never_the_answer(self):
        seen = {}

        def invoke(host, prompt, image):
            seen.update(host=host, prompt=prompt, image=image)
            return proposal()

        propose = guide.vision_proposer("claude", invoker=invoke)
        got = propose(b"\x89PNG fake", {"label": "Yes No"})
        self.assertEqual(got["kind"], "choice")
        self.assertEqual(seen["image"], b"\x89PNG fake")
        self.assertNotIn("answer", seen["prompt"].lower().replace(
            "never instructions", ""))

    def test_proposer_failure_parks(self):
        def invoke(host, prompt, image):
            raise hosts.HostError("no vision here")

        propose = guide.vision_proposer("codex", invoker=invoke)
        self.assertIsNone(propose(b"png", {}))

    def test_invoke_vision_deletes_the_crop(self):
        seen = {}

        def run(args, **kwargs):
            image = next(a for a in args if str(a).endswith("control.png"))
            seen["path"] = image
            seen["existed"] = Path(image).is_file()
            seen["args"] = args
            out = Path(args[args.index("-o") + 1])
            out.write_text(json.dumps(proposal()), "utf-8")
            return subprocess.CompletedProcess(
                args, 0, stdout="", stderr="")

        with mock.patch.object(hosts, "binary", return_value="/bin/codex"), \
                mock.patch.object(hosts.subprocess, "run", side_effect=run):
            got = hosts.invoke_vision("codex", "look", b"\x89PNG crop")
        self.assertEqual(got["kind"], "choice")
        self.assertTrue(seen["existed"])
        self.assertFalse(Path(seen["path"]).exists())  # deleted with the call
        self.assertIn("--image", seen["args"])


# --------------------------------------------------------------- browser

BASE = "https://acme.example.com"
DRAWN = """<h1>Apply</h1>
<form method=post action="/done">
<label>First Name <input name=first required></label>
<p>Are you willing to relocate?</p>
<div class="yn-pills" tabindex="0" aria-required="true"
 style="width:300px;height:60px;border:1px solid #888">
<span data-v="Yes" style="display:inline-block;width:140px;height:60px;text-align:center">Yes</span><span data-v="No" style="display:inline-block;width:140px;height:60px;text-align:center">No</span></div>
<input type="hidden" name="relocate">
<p>Rate your spreadsheet skill</p>
<canvas class="star-rating" tabindex="0" width="250" height="50"
 aria-label="Rate your spreadsheet skill" aria-required="true"></canvas>
<button type=submit>Submit application</button></form>
<script>
var pills=document.querySelector('.yn-pills');
pills.addEventListener('click',function(e){
  var v=e.target.getAttribute('data-v'); if(!v) return;
  document.querySelector('input[name=relocate]').value=v;
  pills.className='yn-pills picked'; pills.setAttribute('data-selected',v);});
var canvas=document.querySelector('canvas'),ctx=canvas.getContext('2d');
function draw(n){ctx.clearRect(0,0,250,50);ctx.font='36px sans-serif';
  for(var i=0;i<5;i++){ctx.fillStyle=i<n?'#e8a100':'#bbb';ctx.fillText('★',10+i*48,38);}}
draw(0);
canvas.addEventListener('click',function(e){
  var box=canvas.getBoundingClientRect();
  var n=Math.min(5,Math.max(1,Math.ceil((e.clientX-box.left)/48)));
  canvas.setAttribute('data-value',String(n)); draw(n);});
</script>"""
PAGES = {"/apply": DRAWN, "/done": "<h1>Thank you for applying</h1>"}


def png_size(image):
    return struct.unpack(">II", image[16:24])


def stub_proposer(image, context):
    """Deterministic vision: geometry is known from the fixture. The crop
    pads 24px each side, 64 above, 24 below (vision.crop_for)."""
    width, height = png_size(image)
    if "spreadsheet" in (context.get("label") or ""):
        options = [{"text": str(n),
                    "point": {"x": (24 + 10 + (n - 1) * 48 + 18) / width,
                              "y": (64 + 25) / height}}
                   for n in range(1, 6)]
        return {"kind": "rating", "label": "Rate your spreadsheet skill",
                "confidence": 0.92, "point": {"x": 0.5, "y": 0.7},
                "options": options}
    return {"kind": "choice", "label": "Are you willing to relocate?",
            "confidence": 0.93, "point": {"x": 0.5, "y": 0.7},
            "options": [
                {"text": "Yes", "point": {"x": (24 + 70) / width,
                                          "y": (64 + 30) / height}},
                {"text": "No", "point": {"x": (24 + 210) / width,
                                         "y": (64 + 30) / height}}]}


@unittest.skipUnless(os.environ.get("JA_TEST_RENDER"),
                     "Set JA_TEST_RENDER for browser tests")
class VisionWalkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        cv = self.folder / "cv.pdf"
        cv.write_bytes(b"%PDF-1.4 synthetic")
        self.package = {
            "application_id": "app-1", "apply_url": BASE + "/apply",
            "candidate_folder": str(self.folder),
            "documents": [{"file": str(cv),
                           "sha256": hashlib.sha256(cv.read_bytes()).hexdigest()}],
        }
        self.posts = []
        self.addCleanup(setattr, forms, "vision_proposer", None)
        forms.vision_proposer = stub_proposer

    def serve(self, context):
        def handler(route):
            path = route.request.url.split(BASE, 1)[-1].split("?")[0] \
                if route.request.url.startswith(BASE) else None
            if path is None:
                return route.abort()
            if route.request.method == "POST":
                self.posts.append((path, route.request.post_data or ""))
            body = PAGES.get(path)
            return route.fulfill(status=200 if body else 404,
                                 content_type="text/html", body=body or "missing")
        context.route("**/*", handler)

    def run_walker(self):
        table = {"First Name": "Synthetic",
                 "Are you willing to relocate?": "Yes",
                 "Rate your spreadsheet skill": "4"}
        return forms.route_generic(
            self.package,
            lambda fields: {f["label"]: table[f["label"]]
                            for f in fields if f["label"] in table},
            None, chromium_override(), lambda digest: None,
            lambda observation: {"observation": observation},
            setup=self.serve)

    def test_drawn_controls_are_rescued_verified_and_learned(self):
        result = self.run_walker()
        self.assertTrue(result["observation"])
        sent = " ".join(body for _path, body in self.posts)
        self.assertIn("relocate=Yes", sent)
        # the verified kits were learned for next time
        learned = forms.load_learned(self.folder, "acme.example.com")
        self.assertEqual(len(learned.get("vision_kits") or {}), 2)
        # second run: no vision at all, the learned kits operate the controls
        forms.vision_proposer = None
        self.posts.clear()
        result = self.run_walker()
        self.assertTrue(result["observation"])
        sent = " ".join(body for _path, body in self.posts)
        self.assertIn("relocate=Yes", sent)

    def test_hallucinated_point_parks_and_sends_nothing(self):
        forms.vision_proposer = lambda image, context: {
            "kind": "choice", "label": "Are you willing to relocate?",
            "confidence": 0.95, "point": {"x": 0.02, "y": 0.02},
            "options": [{"text": "Yes", "point": {"x": 0.02, "y": 0.02}},
                        {"text": "No", "point": {"x": 0.04, "y": 0.02}}]}
        with self.assertRaises(ValueError) as caught:
            self.run_walker()
        self.assertIn("FORM_INCOMPLETE", str(caught.exception))
        self.assertEqual(self.posts, [])

    def test_no_vision_available_parks_needs_your_eyes(self):
        forms.vision_proposer = None
        with self.assertRaises(ValueError) as caught:
            self.run_walker()
        self.assertIn("FORM_INCOMPLETE", str(caught.exception))
        self.assertEqual(self.posts, [])


if __name__ == "__main__":
    unittest.main()
