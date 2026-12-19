"""Bit 80: VIS-PAIR-PROBE-none-P8765-Ebit79-1-A- — app not answering.

Self-heal gates: wake action + address, parallel probe, port
rediscovery on everyday calls, Mac/Windows wake registration.
"""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read(rel):
    return (ROOT / rel).read_text("utf-8")


class PairingWakeTests(unittest.TestCase):
    def test_not_found_offers_open_app_action(self):
        core = read("extension/core.js")
        self.assertIn('"not-found": {ok: false, tone: "failure", '
                      'action: "open-app"', core)
        self.assertIn('const WAKE_URL = "visaly://open";', core)
        self.assertIn("Open Visaly for me", core)
        self.assertIn("keeps checking by itself", core)

    def test_options_wake_button_and_auto_watch(self):
        options = read("extension/options.js")
        self.assertIn('result.action === "open-app"', options)
        self.assertIn("core.WAKE_URL", options)
        self.assertIn("watchForApp", options)
        self.assertIn("90000", options)

    def test_parallel_probe_and_port_rediscovery(self):
        worker = read("extension/service-worker.js")
        self.assertIn("Promise.all(ports.map((port) => probe(port)))",
                      worker)
        self.assertIn("rediscoverPort", worker)
        self.assertIn('note("server-moved"', worker)

    def test_mac_wake_scheme_registered_and_handled(self):
        plist = read("desktop/macos/Info.plist")
        self.assertIn("CFBundleURLTypes", plist)
        self.assertIn("<string>visaly</string>", plist)
        swift = read("desktop/macos/Visaly.swift")
        self.assertIn("open urls: [URL]", swift)
        self.assertIn("startAndLoad()", swift)

    def test_windows_wake_protocol_registered(self):
        ps1 = read("install.ps1")
        self.assertIn(r"HKCU:\Software\Classes\visaly", ps1)
        self.assertIn("URL Protocol", ps1)
        self.assertIn("launch_desktop.pyw", ps1)

    def test_bug_to_gate_registry_entry(self):
        registry = json.loads(read("docs/quality-registry.json"))
        gates = [entry["gate"] for entry in registry]
        self.assertIn("tests/test_bit80_pairing_wake.py", gates)


if __name__ == "__main__":
    unittest.main()
