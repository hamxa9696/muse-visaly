"""Bit 79: bug-to-gate rule + diagnostics redaction.

Every live failure becomes a permanent simulation before its fix
closes: the registry names the gate test and CI token, and this
test fails if either disappears.
"""
import importlib.util, json, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
CI = (ROOT/".github/workflows/checks.yml").read_text("utf-8")
spec = importlib.util.spec_from_file_location(
    "diagnostics_bundle", ROOT/"scripts/diagnostics_bundle.py")
diag = importlib.util.module_from_spec(spec); spec.loader.exec_module(diag)

class QualityRegistry(unittest.TestCase):
    def test_every_live_bug_has_permanent_gate(self):
        rows = json.loads((ROOT/"docs/quality-registry.json").read_text("utf-8"))
        self.assertGreaterEqual(len(rows), 10)
        for row in rows:
            self.assertTrue((ROOT/row["gate"]).exists(), row)
            self.assertIn(row["ci"], CI, row)
    def test_diagnostics_bundle_has_no_secrets(self):
        out = diag.redact("token=abc123 password: hunter2 build bit79-1")
        self.assertNotIn("abc123", out); self.assertNotIn("hunter2", out)
        bundle = diag.bundle()
        self.assertTrue(bundle["stamps_agree"], bundle)
if __name__ == "__main__":
    unittest.main()
