import subprocess, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
class SelfTestGate(unittest.TestCase):
    def test_adversarial_selftest_passes(self):
        r = subprocess.run([sys.executable, "scripts/selftest.py"],
                           cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("mutation score 8/8", r.stdout)
if __name__ == "__main__":
    unittest.main()
