"""Bit 79: proof-first gate classification, stamps, CI coverage.

The Swift bug survived because desktop tests mocked swiftc and no
real compile ran anywhere. These tests pin the mechanism: changed
platform code requires real-platform proof, CI contains that proof,
journey gates run in CI (not only locally), and build stamps agree.
"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "proof_gate", ROOT / "scripts/proof_gate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
CI = (ROOT / ".github/workflows/checks.yml").read_text("utf-8")


class ProofGate(unittest.TestCase):
    def test_swift_change_requires_mac_native_proof(self):
        self.assertIn("mac-native",
                      gate.classify(["desktop/macos/Visaly.swift"]))

    def test_windows_change_requires_windows_proof(self):
        self.assertIn("windows", gate.classify(["install.ps1"]))

    def test_ui_change_requires_contract_and_journey(self):
        hit = gate.classify(["web/src/pages/Setup.tsx"])
        self.assertIn("web-ui", hit)
        self.assertIn("api-contract", hit)

    def test_build_stamps_agree(self):
        stamps = gate.build_stamps()
        self.assertGreater(len(stamps), 3)
        self.assertEqual(len(set(stamps.values())), 1, stamps)

    def test_ci_compiles_swift_for_real(self):
        self.assertIn("swiftc -O", CI)
        self.assertIn("arm64 x86_64", CI)
        self.assertIn("is not native", CI)

    def test_ci_runs_journey_gates_not_only_locally(self):
        self.assertIn("test_journey_render", CI)
        self.assertIn("test_extension_journey_render", CI)

    def test_ci_runs_real_installers_both_platforms(self):
        self.assertIn("install.ps1", CI)
        self.assertIn("./install.sh", CI)

    def test_reality_score_caps_when_platform_unproven(self):
        score, cap = gate.reality_score({"mac-native"}, ["no swiftc"])
        self.assertEqual(score, 3)
        self.assertIn("unproven", cap)
        score, _ = gate.reality_score({"mac-native"}, [])
        self.assertEqual(score, 5)  # Framework v5 L5 platform
        score, _ = gate.reality_score({"form-fill"}, [])
        self.assertEqual(score, 4)  # Framework v5 L4 journey
        self.assertEqual([n for n, _, _ in gate.LADDER], [0, 1, 2, 3, 4, 5])

    def test_ci_runs_proof_gate(self):
        self.assertIn("proof_gate.py", CI)


if __name__ == "__main__":
    unittest.main()
