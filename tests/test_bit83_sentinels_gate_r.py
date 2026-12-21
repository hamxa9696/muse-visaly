"""Bit83 workstream B: sentinel classes, held-out museum, Gate R.

Eight Framework v5 sentinel classes over page snapshots, each with
known-positive/negative controls and false-alarm stats; builder-blind
held-out variants committed by hash only (empty/UNPROVEN in repo);
Gate R temp-data snapshots + upgrade/rollback + offline writer.
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_script(name):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sentinels = load_script("sentinels")
heldout = load_script("museum_heldout")


class SentinelClassTests(unittest.TestCase):
    def test_eight_classes_with_controls(self):
        self.assertEqual(
            ("raw-text", "dead-button", "frozen-timer", "duplicate",
             "console-network", "layout", "sort", "performance"),
            sentinels.CLASSES)
        for name, (positive, negative) in \
                sentinels.run_controls().items():
            with self.subTest(sentinel=name):
                self.assertTrue(positive, f"{name} missed planted bug")
                self.assertTrue(negative, f"{name} false-alarmed clean")

    def test_run_all_clean_and_dirty(self):
        clean = sentinels.CONTROLS["raw-text"][1]
        self.assertEqual([], sentinels.run_all(clean))
        dirty = {**clean, "text": "TASK_FAILED: boom",
                 "console_errors": ["boom"],
                 "perf": {"load_ms": 99999}}
        classes = {f["sentinel"] for f in sentinels.run_all(dirty)}
        self.assertTrue(
            {"raw-text", "console-network", "performance"} <= classes)

    def test_duplicate_is_context_aware(self):
        slots = {"blocks": [
            {"text": "Nothing received in this slot yet.",
             "context": "Your CV"},
            {"text": "Nothing received in this slot yet.",
             "context": "Certificates"}]}
        self.assertEqual([], sentinels.sentinel_duplicate(slots))
        same = {"blocks": [
            {"text": "We may share this with employers you apply to.",
             "context": "trust"},
            {"text": "We may share this with employers you apply to.",
             "context": "trust"}]}
        self.assertTrue(sentinels.sentinel_duplicate(same))

    def test_stats_record_and_false_alarm_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sentinel-stats.json"
            sentinels.record_run(
                [{"sentinel": "layout", "detail": "x"}],
                screen="documents", path=path)
            sentinels.record_run([], screen="writer", path=path)
            stats = sentinels.mark_false_alarm(
                "layout", "sticky footer by design", path=path)
            entry = stats["sentinels"]["layout"]
            self.assertEqual(2, entry["runs"])
            self.assertEqual(1, entry["findings"])
            self.assertEqual(1, entry["false_alarms"])
            self.assertEqual(1.0, entry["false_alarm_rate"])
            self.assertEqual("writer", entry["last_screen"])
            self.assertIsNone(
                stats["sentinels"]["sort"]["false_alarm_rate"])

    def test_committed_stats_file_well_formed(self):
        stats = json.loads(
            (ROOT / "quality/sentinel-stats.json").read_text("utf-8"))
        self.assertEqual(set(sentinels.CLASSES),
                         set(stats["sentinels"]))
        for entry in stats["sentinels"].values():
            self.assertEqual("pass", entry["controls"]["positive"])
            self.assertEqual("pass", entry["controls"]["negative"])

    def test_render_journey_checks_every_shot_screen(self):
        # Bit 84: timer, pairing, extension and zoo screens joined
        # the app journey — every L4 file hooks the sentinels, and
        # the journey's timer/pairing shots assert plain explicitly.
        journey = (ROOT / "tests/test_journey_render.py") \
            .read_text("utf-8")
        self.assertIn("sentinels.check_page(page, screen, errors)",
                      journey)
        self.assertIn("self.assertPlain(page, errors, name)", journey)
        for screen in ("profile-timer-0", "profile-timer-5",
                       "08-old-hello-code-visible",
                       "10-extension-empty-code"):
            self.assertIn(f'"{screen}"', journey)
        extension = (ROOT / "tests/test_extension_journey_render.py") \
            .read_text("utf-8")
        self.assertIn("sentinels.check_page(page, name, errors)",
                      extension)
        self.assertEqual(1, extension.count(".screenshot("),
                         "every extension-journey shot goes via shot()")
        zoo = (ROOT / "tests/test_zoo.py").read_text("utf-8")
        self.assertIn("sentinels.check_page(", zoo)
        self.assertIn('classes=("raw-text", "console-network")', zoo)


class HeldOutTests(unittest.TestCase):
    def test_repo_commitment_committed_hashes_only(self):
        # Bit 84: the Verifier's builder-blind set is committed.
        # Assert committed-state honesty: status, hashes only, no
        # variant content, both variants per sentinel class. The
        # Builder never reads the variants themselves.
        manifest = json.loads(
            (ROOT / "quality/heldout-commitment.json").read_text("utf-8"))
        self.assertEqual("COMMITTED", manifest["status"])
        committed = manifest["committed"]
        self.assertEqual(16, len(committed))
        self.assertTrue(manifest["committed_at"])
        per_class = {}
        for entry in committed:
            self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$")
            self.assertEqual({"id", "bug_class", "expected_sentinel",
                              "sha256"}, set(entry),
                             "hashes only: no variant content in repo")
            self.assertEqual(entry["bug_class"],
                             entry["expected_sentinel"])
            per_class[entry["bug_class"]] = \
                per_class.get(entry["bug_class"], 0) + 1
        self.assertEqual({name: 2 for name in sentinels.CLASSES},
                         per_class)
        self.assertEqual(16, len({e["id"] for e in committed}))
        self.assertEqual(16, len({e["sha256"] for e in committed}))
        process = (ROOT / "quality/HELD-OUT-PROCESS.md").read_text("utf-8")
        self.assertIn("VISALY_HELDOUT_DIR", process)
        self.assertIn("Never store variants in the repo", process)

    def test_external_commit_verify_recall(self):
        with tempfile.TemporaryDirectory() as tmp:
            external = Path(tmp) / "heldout"
            external.mkdir()
            caught = {"id": "heldout-001", "bug_class": "frozen-timer",
                      "expected_sentinel": "frozen-timer",
                      "snapshot": {"timers": [{
                          "label": "Waiting", "text": "1:37",
                          "kind": "timer", "running": True,
                          "samples": [{"at_s": 0, "value_s": 97},
                                      {"at_s": 9, "value_s": 97}]}]}}
            missed = {"id": "heldout-002", "bug_class": "raw-text",
                      "expected_sentinel": "raw-text",
                      "snapshot": {"text": "All plain words here."}}
            (external / "a.json").write_text(json.dumps(caught), "utf-8")
            (external / "b.json").write_text(json.dumps(missed), "utf-8")
            manifest_path = Path(tmp) / "commitment.json"
            manifest = heldout.commit(external, path=manifest_path,
                                      env={})
            self.assertEqual("COMMITTED", manifest["status"])
            self.assertEqual(2, len(manifest["committed"]))
            # Hashes only: no variant content in the manifest.
            self.assertNotIn("snapshot",
                             manifest_path.read_text("utf-8"))
            ok, problems = heldout.verify(external, path=manifest_path)
            self.assertTrue(ok, problems)
            result = heldout.recall(external)
            self.assertEqual((1, 2, 0.5),
                             (result["caught"], result["total"],
                              result["recall"]))
            self.assertEqual(["heldout-002"], result["missed_ids"])
            # Tampering after commitment is caught.
            (external / "a.json").write_text(
                json.dumps({**caught, "id": "heldout-001",
                            "snapshot": {"text": "changed"}}), "utf-8")
            ok, problems = heldout.verify(external, path=manifest_path)
            self.assertFalse(ok)
            self.assertTrue(any("hash drift" in p for p in problems))

    def test_builder_blind_and_in_repo_refusals(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                heldout.commit(Path(tmp), path=Path(tmp) / "m.json",
                               env={"VISALY_ROLE": "builder"})
        with self.assertRaises(ValueError):
            heldout.external_dir(
                {"VISALY_HELDOUT_DIR": str(ROOT / "quality")})
        self.assertIsNone(heldout.external_dir({}))


class GateRTests(unittest.TestCase):
    def test_gate_r_harness_passes_and_names_unproven(self):
        result = subprocess.run(
            [sys.executable, "scripts/gate_r.py"], cwd=ROOT,
            capture_output=True, text=True, timeout=300)
        self.assertEqual(0, result.returncode,
                         result.stdout + result.stderr)
        for scenario in ("fresh", "dirty-stale", "port-conflict",
                         "locked-down", "upgrade-rollback",
                         "offline-writer"):
            self.assertIn(scenario, result.stdout)
        self.assertIn("UNPROVEN", result.stdout)
        self.assertIn("GATE R PASS", result.stdout)

    def test_quality_gate_wires_bit83_b_checks(self):
        result = subprocess.run(
            [sys.executable, "scripts/quality_gate.py"], cwd=ROOT,
            capture_output=True, text=True, timeout=300)
        self.assertEqual(0, result.returncode,
                         result.stdout + result.stderr)
        self.assertIn("sentinel-classes x8 controls+stats", result.stdout)
        self.assertIn("museum-heldout commitment", result.stdout)
        self.assertIn("gate-r harness x6 snapshots", result.stdout)
        self.assertIn("museum-heldout commitment x16", result.stdout)
        self.assertIn("UNPROVEN: museum held-out recall is not "
                      "builder-reproducible", result.stdout)


if __name__ == "__main__":
    unittest.main()
