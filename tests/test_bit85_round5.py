"""Bit85: reference screens, except-pass audit, installer lock,
false-alarm adjudication, checklist reduction, ledger held-out."""
import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Bit85(unittest.TestCase):
    def test_installers_consume_hash_lock_then_no_deps(self):
        for name in ("install.sh", "install.ps1"):
            text = (ROOT / name).read_text("utf-8")
            self.assertIn("--require-hashes", text, name)
            self.assertIn("requirements.lock", text, name)
            self.assertIn("--no-deps", text, name)
            self.assertNotIn("[render,web]", text, name)

    def test_reference_screens_hash_locked(self):
        manifest = json.loads(
            (ROOT / "quality/reference-screens/MANIFEST.json").read_text())
        self.assertGreaterEqual(len(manifest["screens"]), 10)
        for screen in manifest["screens"]:
            data = (ROOT / "quality/reference-screens"
                    / screen["file"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(),
                             screen["sha256"], screen["file"])
            self.assertEqual(screen["data"], "synthetic only")

    def test_except_pass_detector_counts_comment_forms(self):
        gate = (ROOT / "scripts/quality_gate.py").read_text()
        self.assertIn(r"(?:\s*#[^\n]*)?", gate)
        audit = (ROOT / "quality/EXCEPT-PASS-AUDIT.md").read_text()
        baseline = json.loads(
            (ROOT / "quality/banned-baseline.json").read_text())
        total = sum(baseline["counts"]["except-pass"].values())
        self.assertIn("Total audited:", audit)
        self.assertGreaterEqual(total, 73)  # widened detector, audited

    def test_false_alarm_rate_null_until_findings(self):
        doc = (ROOT / "quality/FALSE-ALARM-ADJUDICATION.md").read_text()
        self.assertIn("undefined", doc)
        stats = json.loads(
            (ROOT / "quality/sentinel-stats.json").read_text())
        for entry in stats["sentinels"].values():
            if entry["findings"] == 0:
                self.assertIsNone(entry["false_alarm_rate"])

    def test_checklist_unproven_reduced(self):
        remaining = 0
        for card in (ROOT / "quality/journey-cards").glob("*.md"):
            remaining += card.read_text().count("| UNPROVEN |")
        self.assertLessEqual(remaining, 32)  # was 87 at bit83

    def test_ledger_cites_verifier_heldout(self):
        claims = json.loads((ROOT / "quality/claims.json").read_text())
        held = [c for c in claims
                if c["claim"].startswith("Museum held-out variants recall")]
        self.assertEqual(held[0]["status"], "proven")
        self.assertIn("16/16", held[0]["note"])

    def test_stamps_bit85(self):
        self.assertIn("bit85-1", (ROOT / "web/src/build.ts").read_text())
        manifest = json.loads((ROOT / "extension/manifest.json").read_text())
        self.assertEqual(manifest["version"], "0.85.1")


if __name__ == "__main__":
    unittest.main()
