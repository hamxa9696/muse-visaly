"""Bit 5: faster — prepare ahead, never wait on fixed timers.

These tests assert wait *mechanisms* and cache behaviour, never tight
wall-clock bounds, so CI cannot flake on a slow runner. Measured times live
in docs/FORM-FILLING.md and the upgrade plan, from repeated local runs.
"""

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja import screening
from ja.inputs import read_object
from ja.web import ahead

ROOT = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures"


class WaitMechanismTests(unittest.TestCase):
    """The happy path waits on the page, not on a timer."""

    def test_fill_js_has_no_unjustified_fixed_waits(self):
        script = (ROOT / "src/ja/web/fill.js").read_text("utf-8")
        waits = [int(n) for n in re.findall(r"await wait\((\d+)\)", script)]
        # Remaining fixed waits, each justified in place: the AI job poll
        # (700/1000, a local helper), a failed AI job's backoff (3000, rate
        # respect), a learned upload site with no ready signal (4000, once),
        # key-repeat beats (12) and poll steps inside until/settled (40/60).
        self.assertEqual(sorted(set(waits)), [12, 40, 60, 700, 1000, 3000, 4000])
        for helper in ("var until = async function", "var quiet = function",
                       "MutationObserver"):
            self.assertIn(helper, script)

    def test_walker_settle_waits_for_dom_quiet_not_networkidle(self):
        forms = (ROOT / "src/ja/forms.py").read_text("utf-8")
        self.assertNotIn('wait_for_load_state("networkidle"', forms)
        self.assertIn("QUIET_JS", forms)

    def test_quick_fields_fill_before_lists_essays_and_files(self):
        script = (ROOT / "src/ja/web/fill.js").read_text("utf-8")
        self.assertIn("Quick fields first (Bit 5)", script)
        self.assertIn("f.type === 'file') { return 3; }", script)


class PrepareAheadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "applications" / "APP-abcdef").mkdir(parents=True)

    def _run(self, resolver, url="https://northwind.example/careers/123"):
        package = {"apply_url": url, "company": "Northwind"}
        with mock.patch.object(ahead.state, "folder", return_value=self.folder), \
                mock.patch.object(ahead.state, "db"), \
                mock.patch.object(ahead.tracking, "ready_package", return_value=package), \
                mock.patch.object(ahead, "resolve", side_effect=lambda u, c: u), \
                mock.patch.object(ahead.screening, "resolver_for", return_value=resolver), \
                mock.patch.object(ahead, "fingerprint", return_value="fp-1"):
            return ahead.answer_ahead("APP-abcdef", host="codex",
                                      get=lambda u: (_ for _ in ()).throw(OSError()))

    def test_unpublished_forms_prepare_the_likely_questions(self):
        seen = []

        def resolver(asked):
            seen.append([q["label"] for q in asked])
            return {"Why do you want to work for this company?": "Because reasons."}

        resolver.report = {"unknown": ["What are your salary expectations?"]}
        result = self._run(resolver)
        self.assertFalse(result["published"])
        self.assertEqual([q["label"] for q in ahead.LIKELY], seen[0])
        record = json.loads(
            (self.folder / "applications/APP-abcdef/answers.json").read_text("utf-8"))
        self.assertEqual("fp-1", record["prepared"]["fingerprint"])
        # a likely question unanswered ahead is never remembered as unknown:
        # the real form asks it again in its real words
        self.assertNotIn("What are your salary expectations?", record.get("unknown") or [])

    def test_stale_prepared_answers_are_dropped_when_profile_or_job_changes(self):
        saved = {"answers": {"Why do you want to work for this company?": "Old.",
                             "Notice period": "1 month"},
                 "sources": {"Why do you want to work for this company?": "model"},
                 "prepared": {"fingerprint": "fp-1",
                              "labels": ["Why do you want to work for this company?"]}}
        with mock.patch.object(ahead, "fingerprint", return_value="fp-1"):
            self.assertEqual(saved, ahead.fresh(saved, self.folder, "APP-abcdef"))
        with mock.patch.object(ahead, "fingerprint", return_value="fp-2"):
            fresh = ahead.fresh(saved, self.folder, "APP-abcdef")
        self.assertNotIn("Why do you want to work for this company?", fresh["answers"])
        self.assertEqual("1 month", fresh["answers"]["Notice period"])  # not prepared: stands
        with mock.patch.object(ahead, "fingerprint", return_value=""):
            self.assertEqual(saved, ahead.fresh(saved, self.folder, "APP-abcdef"))


class EarlierParaphraseTests(unittest.TestCase):
    """A prepared answer fills the same question in other words, strictly."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="visaly-speed-")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        sources = self.folder / "onboarding" / "sources"
        sources.mkdir(parents=True)
        (sources / "onboarding-answers.json").write_text(json.dumps({"email": "a@b.example"}))
        profile = read_object(FIXTURES / "profile.json")
        profile["evidence"] = {item["id"]: item for item in profile["evidence"]}
        job = read_object(FIXTURES / "job-uk.json")
        self.facts = screening.Facts(self.folder, profile, job, "Dear Hiring Manager,")

    def test_prepared_essay_reused_for_variant_wording_without_ai(self):
        earlier = {"Why do you want to work for this company?": "Prepared answer."}
        fields = [{"label": "Why do you want to work for our company?",
                   "type": "textarea", "required": True, "options": []}]
        answers, _report = screening.resolve(fields, self.facts, host=None,
                                             earlier=earlier)
        self.assertEqual("Prepared answer.",
                         answers.get("Why do you want to work for our company?"))

    def test_a_different_question_never_reuses_a_prepared_answer(self):
        earlier = {"Why do you want to work for this company?": "Prepared answer."}
        fields = [{"label": "Describe a difficult problem you solved",
                   "type": "textarea", "required": True, "options": []}]
        answers, _report = screening.resolve(fields, self.facts, host=None,
                                             earlier=earlier)
        self.assertNotIn("Describe a difficult problem you solved", answers)


if __name__ == "__main__":
    unittest.main()
