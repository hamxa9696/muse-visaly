"""Bit86: Verifier round-5 corrections stay fixed.

Detector must count same-line ``except OSError: pass`` (setupguide.py:123
was AST site 120 missed by the gate regex); checklist UNPROVEN count is
43 rows explicitly marked (34 full + 9 partial naming a remainder), not
the 32 bare rows bit85 claimed; converted broad guards record failures
through logging instead of swallowing them. Synthetic data only.
"""
import ast
import base64
import importlib.util
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load_gate():
    spec = importlib.util.spec_from_file_location(
        "quality_gate", ROOT / "scripts/quality_gate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DetectorTests(unittest.TestCase):
    def test_detector_counts_every_except_pass_form(self):
        gate = load_gate()
        pattern = gate.BANNED["except-pass"][0]
        positives = [
            "try:\n    x()\nexcept OSError:\n    pass\n",
            "try:\n    x()\nexcept OSError:  # noqa: BLE001\n    pass\n",
            "try: x()\nexcept OSError: pass\n",  # setupguide.py:123 form
            "try: x()\nexcept (OSError, ValueError): pass  # best effort\n",
        ]
        for source in positives:
            self.assertEqual(1, len(re.findall(pattern, source)), source)
        negatives = [
            "try:\n    x()\nexcept OSError:\n    log.warning('x')\n",
            "try:\n    x()\nexcept OSError:\n    pass_through()\n",
            "try: x()\nexcept OSError: raise\n",
        ]
        for source in negatives:
            self.assertEqual(0, len(re.findall(pattern, source)), source)

    def test_detector_agrees_with_independent_ast_count(self):
        gate = load_gate()
        pattern = gate.BANNED["except-pass"][0]
        regex_total = ast_total = 0
        for path in sorted((ROOT / "src/ja").rglob("*.py")):
            if "static" in path.parts:
                continue
            source = path.read_text("utf-8", "ignore")
            regex_total += len(re.findall(pattern, source))
            for node in ast.walk(ast.parse(source)):
                if (isinstance(node, ast.ExceptHandler)
                        and len(node.body) == 1
                        and isinstance(node.body[0], ast.Pass)):
                    ast_total += 1
        self.assertEqual(ast_total, regex_total)


class ChecklistCountTests(unittest.TestCase):
    def test_checklist_unproven_breakdown_is_43_not_32(self):
        gate = load_gate()
        counts = gate.checklist_counts()
        self.assertEqual(120, counts["total"])
        self.assertEqual(34, counts["full_unproven"])
        self.assertEqual(9, counts["partial_unproven"])
        self.assertEqual(43, counts["marked_unproven"])


class BroadGuardRecordingTests(unittest.TestCase):
    def test_selfupdate_corrupt_state_is_recorded_not_swallowed(self):
        from ja import selfupdate
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / selfupdate.STATE_NAME).write_text("{broken", "utf-8")
            with self.assertLogs("ja.selfupdate", level="WARNING"):
                self.assertEqual({}, selfupdate.load_state(folder))

    def test_hosts_log_failure_is_recorded_not_swallowed(self):
        from ja import hosts

        def broken_log(*args):
            raise OSError("locked")

        with self.assertLogs("ja.hosts", level="WARNING"):
            hosts._log_safely(broken_log, "kind")


class UnicodeSpacesDocumentTests(unittest.TestCase):
    def test_unicode_name_in_folder_with_spaces_sorts(self):
        from ja.web import firstrun, vault
        with tempfile.TemporaryDirectory(prefix="visaly bit86 ") as tmp:
            with mock.patch.dict(os.environ, {"JA_DATA_HOME": tmp,
                                              "JA_NO_NOTIFY": "1"}):
                firstrun.start("Alex Example", "alex@example.com")
                text = ("Alex Example\nSenior Manager, Northwind 2020-2024\n"
                        "Led café ☕ delivery teams. " * 10)
                data = base64.b64encode(text.encode()).decode()
                result = vault.upload("CV — Alex ☕.txt", data,
                                      "My Documents/CVs")
                self.assertIn("Alex", result["name"])
                names = [d["name"] for d in vault.documents()["documents"]]
                self.assertTrue(any("Alex" in name for name in names), names)


class StampTests(unittest.TestCase):
    def test_stamps_bit86(self):
        import json
        self.assertIn("bit86-1", (ROOT / "web/src/build.ts").read_text())
        manifest = json.loads((ROOT / "extension/manifest.json").read_text())
        self.assertEqual("0.86.1", manifest["version"])


if __name__ == "__main__":
    unittest.main()
