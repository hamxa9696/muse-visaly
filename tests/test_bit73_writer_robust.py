"""Bit 73: probe, robust JSON, budget/cache hardening."""
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ja import hosts  # noqa: E402


class ParseTests(unittest.TestCase):
    def test_prose_braces_and_two_objects(self):
        self.assertEqual({"a": 1}, hosts.parse_json(
            'Here {note} is it: {"a": 1} and {"b": 2}'))
        self.assertEqual({"a": "x,}"}, hosts.parse_json('{"a": "x,}",}'))

    def test_truncated_raises_plain(self):
        with self.assertRaises(ValueError):
            hosts.parse_json('{"a": [1, 2')


class ProbeTests(unittest.TestCase):
    def test_probe_ok_and_missing(self):
        with TemporaryDirectory() as tmp:
            if sys.platform == "win32":  # no shebang exec on Windows
                exe = Path(tmp) / "codex.cmd"
                exe.write_text("@echo codex-cli 1.2.3\r\n", "utf-8")
            else:
                exe = Path(tmp) / "codex"
                exe.write_text("#!/bin/sh\necho codex-cli 1.2.3\n", "utf-8")
                exe.chmod(0o755)
            with mock.patch.object(hosts, "binary", return_value=str(exe)):
                ok, code, _words, version = hosts.probe("codex")
            self.assertTrue(ok)
            self.assertIn("1.2.3", version)
            with mock.patch.object(hosts, "binary", return_value=None):
                ok, code, _w, _v = hosts.probe("codex")
            self.assertFalse(ok)
            self.assertEqual("VIS-WRITER-START", code)


class BudgetTests(unittest.TestCase):
    def test_corrupt_ledger_never_crashes_guard(self):
        with TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"JA_DATA_HOME": tmp}):
                calls = hosts._calls()
                (calls / "usage-ledger.jsonl").write_text(
                    'garbage\n["x", "y"]\n[1, 2, 3]\n', "utf-8")
                est = hosts.budget_guard(
                    "claude", "hello",
                    {"limits": {"max_prompt_tokens": 32000,
                                "daily_token_budget": 250000}})
            self.assertGreater(est, 0)

    def test_cache_key_changes_with_model_config(self):
        a = hosts._cache_path("p", {"hosts": {"codex": {"standard": {}}}})
        b = hosts._cache_path(
            "p", {"hosts": {"codex": {"standard": {"model": "x"}}}})
        self.assertNotEqual(a, b)


if __name__ == "__main__":
    unittest.main()
