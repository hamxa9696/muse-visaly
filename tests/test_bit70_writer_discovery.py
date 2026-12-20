"""Bit 70: writer discovery/selection under a Mac GUI PATH.

A Finder/Dock-launched app inherits launchd's minimal PATH: no
Homebrew, no nvm/volta/mise, no npm-global. The writer must still be
found, its env-node shim must still run, a signed-out chosen writer
must not shadow a ready one, and a profile build must fall back to
the other writer instead of ending setup."""
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ja import hosts  # noqa: E402


def _exe(folder, name, body="#!/bin/sh\nexit 0\n"):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(body, "utf-8")
    path.chmod(0o755)
    return path


class DiscoveryTests(unittest.TestCase):
    def test_gui_path_still_finds_nvm_and_volta_writers(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            codex = _exe(home / ".nvm/versions/node/v22.1.0/bin", "codex")
            claude = _exe(home / ".volta/bin", "claude")
            with mock.patch.object(Path, "home", return_value=home), \
                    mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}), \
                    mock.patch.object(hosts, "bundled", return_value=None):
                self.assertEqual(str(codex), hosts.binary("codex"))
                self.assertEqual(str(claude), hosts.binary("claude"))

    def test_augmented_path_keeps_inherited_and_adds_candidates(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".local/bin").mkdir(parents=True)
            with mock.patch.object(Path, "home", return_value=home):
                path = hosts.augmented_path(
                    {"PATH": os.pathsep.join(["/usr/bin", "/bin"])})
            self.assertIn(str(home / ".local/bin"), path.split(os.pathsep))
            self.assertIn("/usr/bin", path.split(os.pathsep))

    def test_plan_environment_repairs_gui_env(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".local/bin").mkdir(parents=True)
            with mock.patch.object(Path, "home", return_value=home), \
                    mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"},
                                    clear=True):
                env = hosts.plan_environment({"billing": "plan"})
            self.assertIn(str(home / ".local/bin"), env["PATH"])
            self.assertTrue(env.get("HOME") or env.get("USERPROFILE"))
            self.assertIn("UTF-8", env["LANG"])

    @unittest.skipIf(sys.platform == "win32", "posix shebang")
    def test_env_node_shim_runs_with_found_node(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            shim = _exe(home / ".npm-global/bin", "codex",
                        "#!/usr/bin/env node\nconsole.log(1)\n")
            node = _exe(home / ".nvm/versions/node/v22.1.0/bin", "node")
            # Isolate from the real machine: CI Macs have a real
            # /opt/homebrew/bin/node, which binary() would find first.
            real_dirs = hosts.candidate_dirs
            with mock.patch.object(Path, "home", return_value=home), \
                    mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}), \
                    mock.patch.object(
                        hosts, "candidate_dirs",
                        side_effect=lambda: [d for d in real_dirs()
                                             if str(d).startswith(tmp)]):
                self.assertEqual([str(node), str(shim)], hosts.launcher(str(shim)))


class SelectionTests(unittest.TestCase):
    def _patch(self, found, signed):
        return (mock.patch.object(hosts, "binary",
                                  side_effect=lambda h: f"/x/{h}" if found.get(h) else None),
                mock.patch.object(hosts, "signed_in",
                                  side_effect=lambda h: signed.get(h)))

    def test_signed_out_choice_yields_to_ready_writer(self):
        b, s = self._patch({"codex": 1, "claude": 1},
                           {"codex": False, "claude": True})
        with b, s:
            self.assertEqual("claude", hosts.preferred_writer("codex"))

    def test_choice_kept_when_ready_or_unknown(self):
        b, s = self._patch({"codex": 1, "claude": 1},
                           {"codex": None, "claude": True})
        with b, s:
            self.assertEqual("codex", hosts.preferred_writer("codex"))

    def test_local_choice_uses_ready_cloud_writer(self):
        b, s = self._patch({"codex": 1}, {"codex": True})
        with b, s:
            self.assertEqual("codex", hosts.preferred_writer("local"))

    def test_none_installed(self):
        b, s = self._patch({}, {})
        with b, s:
            self.assertIsNone(hosts.preferred_writer("codex"))


class FallbackTests(unittest.TestCase):
    def test_compile_profile_falls_back_to_other_writer(self):
        calls = []

        def invoker(host, tier, prompt, config):
            calls.append(host)
            if host == "codex":
                raise hosts.HostError("codex is not logged in")
            return '{"ok": true}'

        with mock.patch.object(hosts, "fallback", return_value="claude"), \
                mock.patch.object(hosts, "limited", return_value=False), \
                mock.patch.object(hosts, "_broken", return_value=False):
            raw, who = hosts._reached("compile_profile", None, "codex",
                                      "standard", "p", {}, None, invoker)
        self.assertEqual(["codex", "claude"], calls)
        self.assertEqual("claude", who)

    def test_batch_kind_keeps_single_writer(self):
        def invoker(host, tier, prompt, config):
            raise hosts.HostError("boom")

        with self.assertRaises(hosts.HostError):
            hosts._reached("write_letter", None, "codex", "standard",
                           "p", {}, None, invoker)


if __name__ == "__main__":
    unittest.main()
