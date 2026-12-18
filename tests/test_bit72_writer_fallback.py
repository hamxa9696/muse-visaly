"""Bit 72: writer-down deterministic fallback + salvage overflow."""
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ja import hosts, onboard  # noqa: E402

CV = """Alex Rivera
Delivery Manager at Northwind Ltd, Jan 2021 - Present
- Led a team of six and shipped 30 products for enterprise clients.
- Cut client onboarding time by half through a new checklist.
Programme Manager | Contoso Group | 2018 - 2020
- Delivered a migration for 400 users across three offices.
"""


def _folder(tmp):
    folder = Path(tmp)
    sources = onboard.workspace(folder)
    (sources / onboard.ANSWERS_FILE).write_text(json.dumps(
        {"name": "Alex Rivera", "email": "alex@example.com",
         "city": "London"}), "utf-8")
    (sources / "cv.txt").write_text(CV, "utf-8")
    (sources.parent / "cv.txt.txt").write_text(CV, "utf-8")
    return folder


class FallbackTests(unittest.TestCase):
    def test_deterministic_draft_parses_roles_and_bullets(self):
        with TemporaryDirectory() as tmp:
            folder = _folder(tmp)
            payload = onboard.compile_payload(folder)
            draft = onboard.deterministic_draft(folder, payload)
            self.assertIsNotNone(draft)
            roles = [e for e in draft["evidence"] if e["type"] == "role"]
            ach = [e for e in draft["evidence"] if e["type"] == "achievement"]
            self.assertGreaterEqual(len(roles), 1)
            self.assertGreaterEqual(len(ach), 2)
            self.assertEqual("Northwind Ltd", roles[0]["company"])

    def test_writer_auth_failure_stages_local_read_draft(self):
        with TemporaryDirectory() as tmp:
            folder = _folder(tmp)

            def invoker(*a, **k):
                raise hosts.HostError("401 Unauthorized")

            staged = onboard.compile_and_stage(
                folder, host="codex", invoker=invoker)
            self.assertEqual("local-read", staged["tier"])
            self.assertEqual("VIS-WRITER-AUTH", staged["fallback"])
            self.assertIn("read this draft", staged["notice"])

    def test_cancel_never_falls_back(self):
        with TemporaryDirectory() as tmp:
            folder = _folder(tmp)
            with self.assertRaises(ValueError):
                onboard.compile_and_stage(
                    folder, host="codex",
                    invoker=lambda *a, **k: "{}",
                    cancelled=lambda: True)


class SalvageOverflowTests(unittest.TestCase):
    def test_overflows_trimmed_not_fatal(self):
        with TemporaryDirectory() as tmp:
            folder = _folder(tmp)
            draft = {
                "name": "Alex Rivera" + "x" * 200,
                "contact": ["London", "London", "alex@example.com"],
                "evidence": [
                    {"id": "EV-1", "type": "role", "inferred": True,
                     "title": "Delivery Manager", "company": "Northwind Ltd",
                     "city": "London", "start": "2021-01", "end": "2020-01",
                     "description": "d" * 900, "source": "cv.txt",
                     "source_span": "s" * 500},
                    {"id": "EV-2", "type": "achievement", "parent_id": "EV-1",
                     "description": "Led a team of six and shipped 30 products.",
                     "bullet": "Led a team of six and shipped 30 products.",
                     "skills": ["Delivery", "Delivery", "Planning"],
                     "source": "cv.txt", "source_span": "Led a team"}],
                "positionings": [{"id": "POS-1", "titles": ["Delivery Manager"],
                                  "summaries": [{"id": "SUM-1",
                                                 "text": "Delivery Manager at Northwind Ltd.",
                                                 "evidence_ids": ["EV-1", "EV-2"]}]}],
                "synonyms": {}}
            salvaged = onboard.salvage_draft(
                draft, folder, {"name": "Alex Rivera", "city": "London"})
            role = salvaged["evidence"][0]
            self.assertIsNone(role["end"])
            self.assertLessEqual(len(role["description"]), 350)
            self.assertEqual(["Delivery", "Planning"],
                             salvaged["evidence"][1]["skills"])


if __name__ == "__main__":
    unittest.main()
