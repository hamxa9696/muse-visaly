"""Chaos/soak (Bit 26): the machine misbehaves, the form survives."""

import errno
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja import chaos, downloads


class ChaosTests(unittest.TestCase):
    def test_every_scenario_passes(self):
        report = chaos.run(forms=10)
        failures = [item for item in report["scenarios"] if not item["ok"]]
        self.assertEqual([], failures)
        self.assertEqual(9, len(report["scenarios"]))
        self.assertTrue(report["ok"])

    def test_soak_fifty_forms_bounded(self):
        result = chaos.soak(50)
        self.assertEqual(50, result["done"])
        self.assertLess(result["seconds"], 30)
        self.assertGreater(result["per_form_ms"], 0)

    def test_report_is_plain_and_complete(self):
        text = chaos.markdown(chaos.run(forms=5))
        self.assertIn("browser killed mid-fill", text)
        self.assertIn("Soak: 5 forms", text)
        self.assertIn("nothing submitted", text)

    def test_disk_full_save_parks_plainly_without_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            real_write = Path.write_bytes

            def full(self, data):
                if self.suffix == ".part":
                    raise OSError(errno.ENOSPC, "No space left on device")
                return real_write(self, data)

            with mock.patch.object(Path, "write_bytes", full):
                with self.assertRaises(ValueError) as caught:
                    downloads.save(folder, b"%PDF-1.4 fictional",
                                   "confirmation.pdf")
            self.assertIn("space", str(caught.exception).lower())
            self.assertEqual([], list((folder / "documents").glob("*.part")))


if __name__ == "__main__":
    unittest.main()
