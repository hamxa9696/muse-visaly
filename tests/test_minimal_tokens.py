import os, unittest
from unittest import mock
from ja import hosts
from ja.web import tasks

class MinimalTokensTest(unittest.TestCase):
    def test_routing_minimal(self):
        r = hosts.routing()
        self.assertEqual(r["limits"]["parallel_writes"], 1)
        self.assertEqual(r["hosts"]["codex"]["standard"]["effort"], "low")
        self.assertEqual(r["tasks"]["salary_estimate"], "small")
        self.assertEqual(r["tasks"]["compile_profile"], "standard")
    def test_budget_guard_counts_codex_overhead(self):
        cfg = {"limits": {"max_prompt_tokens": 15000, "daily_token_budget": 0}}
        with self.assertRaises(hosts.HostError):
            hosts.budget_guard("codex", "x" * 8000, cfg)
        self.assertEqual(hosts.budget_guard("claude", "x" * 8000, cfg), 2000)
    def test_ask_one_attempt_no_escalation(self):
        calls = []
        def fake(host, tier, prompt, config=None):
            calls.append(tier); return '{"bad": 1}'
        with self.assertRaises(hosts.TaskFailed):
            hosts.ask("salary_estimate", {"q": 1}, lambda r: (_ for _ in ()).throw(ValueError("no")),
                      host="codex", invoker=fake)
        self.assertEqual(calls, ["small"])
    def test_prepare_ahead_off_by_default(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(tasks, "add") as add:
            tasks.answer_ahead_later({"payload_json": '{"app_id": "A1"}'})
            add.assert_not_called()
if __name__ == "__main__":
    unittest.main()

class DeskRecoveryTest(unittest.TestCase):
    def test_missing_task_requeues_instead_of_wedging(self):
        from ja.web import campaign
        data = {"items": [], "log": [], "countries": ["GB"], "current": 0}
        item = {"company": "Acme", "title": "Role", "stage": "reading",
                "vacancy_id": "V1", "app_id": None, "task_id": 999999}
        with mock.patch.object(campaign, "_task", return_value=None), \
                mock.patch.object(campaign.tasks, "add", return_value=42) as add:
            self.assertTrue(campaign._step_item(data, item))
        self.assertEqual(item["task_id"], 42)
        add.assert_called_once_with("prepare", "V1")

class RealChromeRoutingTest(unittest.TestCase):
    def test_open_url_refuses_when_extension_not_ready(self):
        from ja import extension_place
        with mock.patch.object(extension_place, "status",
                               return_value={"readiness": {"ready": False}}):
            got = extension_place.open_url(".", "https://example.com/job")
        self.assertFalse(got["opened"])
    def test_handoff_prefers_real_chrome(self):
        import inspect
        from ja.web import handoff
        src = inspect.getsource(handoff._open_filled)
        self.assertIn('home = "extension" if _ready else "window"', src)
        self.assertIn("opens in ", src)

class TrustDedupeTest(unittest.TestCase):
    def test_same_declaration_once(self):
        from ja import trustcheck
        label = "I declare " + "very long legal words " * 20
        got = trustcheck.build(
            answers=[{"label": label, "value": "Yes", "provenance": "ai"}],
            parked=[{"label": label, "required": True, "reason_code": "declaration"}],
            declarations=[{"label": label, "ticked": False},
                          {"label": label, "ticked": False}])
        joined = " ".join(got["blockers"])
        self.assertLessEqual(joined.count("I declare"), 1)
        self.assertEqual(len(got["declarations"]), 1)
        self.assertIn("need you below", got["detail"])
