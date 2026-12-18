"""Bit 77: three servers (51/69/75) — adopt newest, retire stale own."""
import unittest
from pathlib import Path

from ja import desktop_launch

ROOT = Path(__file__).resolve().parents[1]


def own_command(pid):
    return f"{ROOT}/.venv/bin/python -m ja.web.app --no-browser"


class SingleServerTests(unittest.TestCase):
    def test_adopts_newest_and_stops_stale_own(self):
        states = {8765: ("stale", "bit51-1"), 8768: ("current", "bit75-1"),
                  8769: ("stale", "bit69-1")}
        stopped = []

        def probe_url(url):
            port = int(url.rsplit(":", 1)[1])
            if port in stopped:
                return {"state": "down", "build": "", "status": None,
                        "expected": "bit77-1"}
            state, build = states.get(port, ("down", ""))
            # bit75 counts current vs expected bit75 in this simulation
            return {"state": state, "build": build, "status": 200,
                    "expected": "bit75-1"}

        result = desktop_launch.ensure_current_server(
            url="http://127.0.0.1:8765", probe_url=probe_url,
            pids_fn=lambda port: [1000 + port],
            command_fn=own_command,
            stopper=lambda pid: stopped.append(pid - 1000),
            sleeper=lambda _s: None)
        self.assertTrue(result["server_ready"])
        self.assertEqual(8768, result["port"])
        self.assertEqual("bit75-1", result["build"])
        self.assertEqual({8765, 8769}, set(stopped))

    def test_busy_writer_server_not_stopped(self):
        states = {8765: ("current", "bit77-1"), 8768: ("stale", "bit51-1")}

        def probe_url(url):
            port = int(url.rsplit(":", 1)[1])
            state, build = states.get(port, ("down", ""))
            return {"state": state, "build": build, "status": 200,
                    "expected": "bit77-1"}

        cleanup = desktop_launch.cleanup_stale_servers(
            8765, probe_url=probe_url, pids_fn=lambda port: [42],
            command_fn=own_command,
            stopper=lambda pid: self.fail("busy must not stop"),
            children_fn=lambda pid: ["/usr/local/bin/codex exec -"],
            sleeper=lambda _s: None, ports=[8765, 8768])
        self.assertEqual([8768], cleanup["busy_ports"])
        self.assertEqual([], cleanup["stopped_ports"])

    def test_foreign_server_never_stopped(self):
        def probe_url(url):
            port = int(url.rsplit(":", 1)[1])
            state = "stale" if port == 8768 else "down"
            return {"state": state, "build": "", "status": 404,
                    "expected": "bit77-1"}

        cleanup = desktop_launch.cleanup_stale_servers(
            8765, probe_url=probe_url, pids_fn=lambda port: [42],
            command_fn=lambda pid: "/usr/bin/python -m http.server",
            stopper=lambda pid: self.fail("foreign must not stop"),
            children_fn=lambda pid: [], sleeper=lambda _s: None,
            ports=[8765, 8768])
        self.assertEqual([8768], cleanup["kept_ports"])


if __name__ == "__main__":
    unittest.main()
