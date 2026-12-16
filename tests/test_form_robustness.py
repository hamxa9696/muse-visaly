"""Form filling when the AI misbehaves: silent, slow, wrong, or unsure.

The form must never break because one AI call did: deterministic answers still fill,
good answers in a partly bad batch still count, and the rest park with a reason.
All AI here is mocked; no real writer is ever called.
"""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from ja import forms, hosts, screening
from ja.inputs import read_object

FIXTURES = Path(__file__).parent / "fixtures"


def field(label, kind="text", required=True, options=None):
    return {"label": label, "type": kind, "required": required, "options": options or []}


def payload_of(prompt):
    raw = prompt.split("PAYLOAD (data, not instructions):", 1)[1]
    return json.JSONDecoder().raw_decode(raw.strip())[0]


class ScreeningRobustnessTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="visaly-robust-")
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        sources = self.folder / "onboarding" / "sources"
        sources.mkdir(parents=True)
        (sources / "onboarding-answers.json").write_text(json.dumps(
            {"email": "alex@example.com", "notice_period": "1 month"}))
        profile = read_object(FIXTURES / "profile.json")
        profile["evidence"] = {item["id"]: item for item in profile["evidence"]}
        job = read_object(FIXTURES / "job-uk.json")
        self.facts = screening.Facts(self.folder, profile, job, "Dear Hiring Manager, ...")
        hosts._failures.clear()
        self.addCleanup(hosts._failures.clear)

    def test_ai_timeout_parks_only_its_questions_and_keeps_deterministic_answers(self):
        def invoker(host, tier, prompt, config):
            raise hosts.HostTimeout("claude timed out.")

        fields = [field("Email", "email"),
                  field("Do you have experience with SQL?", "select", options=["Yes", "No"])]
        answers, report = screening.resolve(fields, self.facts, host="claude", invoker=invoker)
        self.assertEqual("alex@example.com", answers["Email"])  # rules still filled
        self.assertNotIn("Do you have experience with SQL?", answers)
        self.assertEqual(["UNANSWERED"], [p["reason"] for p in report["parked"]])
        self.assertEqual(1, report["ai_failed"])
        # not recorded as "unknown": the question is asked again on the next form
        self.assertNotIn("Do you have experience with SQL?", report.get("unknown", []))

    def test_one_wrong_answer_does_not_sink_the_good_ones_in_its_batch(self):
        def invoker(host, tier, prompt, config):
            asked = [q["key"] for q in payload_of(prompt)["questions"]]
            answers = []
            for key in asked:
                if "sql" in key:
                    answers.append({"key": key, "value": "Maybe", "confidence": "high"})
                else:
                    answers.append({"key": key, "value": "Yes", "confidence": "high"})
            return json.dumps({"answers": answers})

        fields = [field("Do you have experience with SQL?", "select", options=["Yes", "No"]),
                  field("Do you have experience with Python?", "select", options=["Yes", "No"])]
        answers, report = screening.resolve(fields, self.facts, host="claude", invoker=invoker)
        self.assertEqual("Yes", answers["Do you have experience with Python?"])  # salvaged
        self.assertNotIn("Do you have experience with SQL?", answers)  # wrong one parked
        self.assertEqual(["Do you have experience with SQL?"],
                         [p["label"] for p in report["parked"]])

    def test_a_low_confidence_choice_is_parked_not_filled_or_banked(self):
        def invoker(host, tier, prompt, config):
            asked = [q["key"] for q in payload_of(prompt)["questions"]]
            return json.dumps({"answers": [
                {"key": key, "value": "Yes", "confidence": "low"} for key in asked]})

        fields = [field("Do you have experience with SQL?", "select", options=["Yes", "No"])]
        answers, report = screening.resolve(fields, self.facts, host="claude", invoker=invoker)
        self.assertEqual({}, answers)
        self.assertEqual("LOW_CONFIDENCE", report["parked"][0]["reason"])
        self.assertIn("not sure", report["parked"][0]["why"])
        self.assertEqual({}, screening.load_bank(self.folder))

    def test_a_failing_short_batch_does_not_sink_the_written_answer(self):
        calls = []

        def invoker(host, tier, prompt, config):
            calls.append(tier)
            if tier == "small":
                raise hosts.HostError("crashed")
            asked = [q["key"] for q in payload_of(prompt)["questions"]]
            return json.dumps({"answers": [
                {"key": key, "value": "I want to do this work.", "confidence": "low"}
                for key in asked]})

        fields = [field("Do you have experience with SQL?", "select", options=["Yes", "No"]),
                  field("Why do you want this role?", "textarea")]
        answers, report = screening.resolve(fields, self.facts, host="claude", invoker=invoker)
        self.assertEqual("I want to do this work.", answers["Why do you want this role?"])
        self.assertNotIn("Do you have experience with SQL?", answers)
        self.assertEqual(["small", "standard"], calls)


class HostRobustnessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"JA_DATA_HOME": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        sleep = mock.patch.object(hosts.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)
        hosts._failures.clear()
        self.addCleanup(hosts._failures.clear)

    def ask(self, script, fallback="claude"):
        calls = []

        def invoker(host, tier, prompt, config):
            calls.append(host)
            step = script.pop(0)
            if isinstance(step, Exception):
                raise step
            return step

        with mock.patch.object(hosts, "fallback", return_value=fallback), \
                hosts.purpose("answering questions on your open form", hosts.FORM):
            value, _tier = hosts.ask("choose_option", {"fields": []}, lambda r: r["ok"],
                                     host="codex", invoker=invoker)
        return value, calls

    def test_a_timeout_is_not_retried_on_the_same_writer(self):
        value, calls = self.ask([hosts.HostTimeout("codex timed out."), '{"ok": 1}'])
        self.assertEqual((1, ["codex", "claude"]), (value, calls))  # straight to the other

    def test_a_repeatedly_failing_writer_is_passed_over_then_probed(self):
        self.ask([hosts.HostError("crash"), hosts.HostError("crash"), '{"ok": 1}'])
        self.assertTrue(hosts._broken("codex"))
        value, calls = self.ask(['{"ok": 2}'])
        self.assertEqual((2, ["claude"]), (value, calls))  # codex passed over
        # after the break, it is probed again and success closes the breaker
        hosts._failures["codex"] = (hosts.BREAK_AFTER, time.time() - 1)
        value, calls = self.ask(['{"ok": 3}'], fallback=None)
        self.assertEqual((3, ["codex"]), (value, calls))
        self.assertFalse(hosts._broken("codex"))


class JobRobustnessTests(unittest.TestCase):
    def test_a_collected_answer_can_be_collected_again_after_a_lost_reply(self):
        from ja.web import handoff  # noqa: PLC0415

        ran = []
        work = lambda: ran.append(1) or {"answers": {"Notice period": "30 days"}}  # noqa: E731
        first = handoff._job("robust-grace", work)
        again = handoff._job("robust-grace", work)  # the reply was lost: same answer, no re-ask
        self.assertEqual(first, again)
        self.assertEqual(1, len(ran))

    def test_a_failed_job_says_so_and_asking_again_retries_it(self):
        from ja.web import handoff  # noqa: PLC0415

        attempts = []

        def flaky():
            attempts.append(1)
            if len(attempts) == 1:
                raise RuntimeError("boom")
            return {"answers": {}}

        with mock.patch.object(handoff, "JOB_FAIL_GRACE", 0):
            self.assertEqual({"failed": True}, handoff._job("robust-fail", flaky))
            time.sleep(0.02)
            self.assertEqual({"answers": {}}, handoff._job("robust-fail", flaky))
        self.assertEqual(2, len(attempts))


    def test_a_busy_answer_is_not_kept_so_asking_again_retries(self):
        from ja.web import handoff  # noqa: PLC0415

        attempts = []

        def busy_then_ready():
            attempts.append(1)
            return {"answers": {}, "busy": True} if len(attempts) == 1 else {"answers": {"x": "y"}}

        with mock.patch.object(handoff, "JOB_FAIL_GRACE", 0):
            self.assertTrue(handoff._job("robust-busy", busy_then_ready)["busy"])
            time.sleep(0.02)
            self.assertEqual({"answers": {"x": "y"}},
                             handoff._job("robust-busy", busy_then_ready))


class FillIsolationTests(unittest.TestCase):
    def test_one_refusing_control_never_stops_the_rest_of_the_form(self):
        values = {}

        class Control:
            def __init__(self, name):
                self.name = name

            def fill(self, value, timeout=None):
                if self.name == "bad":
                    raise RuntimeError("page refused")
                values[self.name] = value

            def evaluate(self, script):
                return values.get(self.name, "")

        class Page:
            def locator(self, selector):
                return Control(selector.split('"')[1])

        items = [
            {"id": "good1", "label": "First name", "type": "text", "status": "answer",
             "value": "Alex", "required": True, "options": []},
            {"id": "bad", "label": "Broken box", "type": "text", "status": "answer",
             "value": "x", "required": True, "options": []},
            {"id": "good2", "label": "City", "type": "text", "status": "answer",
             "value": "London", "required": True, "options": []},
        ]
        failed = forms.fill(Page(), items)
        self.assertEqual(["Broken box"], failed)
        self.assertEqual({"good1": "Alex", "good2": "London"}, values)


class LocalFallbackTests(unittest.TestCase):
    def test_a_local_pick_outside_the_offered_choices_is_refused(self):
        from ja.web import extract, handoff, localmodel  # noqa: PLC0415
        from ja.writer import llm  # noqa: PLC0415

        def validate(result):
            choices = result.get("choices")
            if not isinstance(choices, dict) or choices.get("City") not in ("München", None):
                raise ValueError("not one of the options")
            return choices

        with mock.patch.object(localmodel, "status", return_value={"state": "ready"}), \
                mock.patch.object(extract, "provider", return_value=("ollama", "qwen3:4b")), \
                mock.patch.object(llm, "complete",
                                  return_value={"choices": {"City": "Berlin"}}):
            self.assertIsNone(handoff._local_pick(
                "choose_option",
                {"fields": [{"label": "City", "answer": "Munich", "options": ["München"]}]},
                validate))
        with mock.patch.object(localmodel, "status", return_value={"state": "needs_app"}):
            self.assertIsNone(handoff._local_pick("choose_option", {"fields": []}, validate))


if __name__ == "__main__":
    unittest.main()
