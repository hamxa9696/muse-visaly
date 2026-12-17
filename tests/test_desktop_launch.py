"""Desktop launcher server-start contract.

Regression: the server child was spawned with no cwd and no
PYTHONPATH. The parent script inserts src into its own sys.path,
which the child does not inherit, and a shortcut's working
directory may be the Desktop — so the child could die instantly
(ModuleNotFoundError), silently under pythonw, and the dashboard
opened anyway to a dead page. These tests pin: cwd + PYTHONPATH +
log capture for the child, HTTP proof before opening, plain
failure with no browser open, and the already-running path.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from ja import desktop_launch, extension_place  # noqa: E402


class FakeProc:
    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


class FakeHelper:
    def chrome_profiles(self):
        return [{"name": "Work", "directory": "Profile 2"}]

    def find_chrome(self):
        return "chrome"

    def launch_command(self, chrome, directory, url):
        return [chrome, f"--profile-directory={directory}", url]

    def system_name(self):
        return "test"


class LauncherCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name) / "data"
        env = mock.patch.dict(os.environ,
                              {"JA_DATA_HOME": str(self.data)})
        env.start()
        self.addCleanup(env.stop)
        self.log = self.data / "visaly-launcher.log"
        self.opened = []
        self.notes = []

    def notify(self, log_file):
        message = (f"Visaly could not start. A report was saved: "
                   f"{log_file}. Send that file for help.")
        self.notes.append(message)
        return message


class ChildContract(LauncherCase):
    def test_child_gets_cwd_pythonpath_log_and_devnull(self):
        captured = {}

        def runner(command, **kwargs):
            captured["command"] = command
            captured.update(kwargs)
            return FakeProc()

        with mock.patch.dict(os.environ,
                             {"PYTHONPATH": "/somewhere/else"}):
            desktop_launch._start_server(runner=runner,
                                         log_file=self.log)
        self.assertEqual(captured["command"][1:],
                         ["-m", "ja.web.app", "--no-browser"])
        self.assertEqual(captured["cwd"], str(desktop_launch.repo_root()))
        pythonpath = captured["env"]["PYTHONPATH"].split(os.pathsep)
        self.assertEqual(pythonpath[0],
                         str(desktop_launch.repo_root() / "src"))
        self.assertIn("/somewhere/else", pythonpath)
        self.assertEqual(captured["stdin"], subprocess.DEVNULL)
        self.assertEqual(captured["stderr"], subprocess.STDOUT)
        self.assertTrue(self.log.is_file())
        self.assertIn("Visaly start", self.log.read_text("utf-8"))
        if sys.platform == "win32":
            self.assertIn("creationflags", captured)
        else:
            self.assertTrue(captured["start_new_session"])

    def test_windows_child_is_detached(self):
        captured = {}

        def runner(command, **kwargs):
            captured.update(kwargs)
            return FakeProc()

        with mock.patch.object(sys, "platform", "win32"):
            desktop_launch._start_server(runner=runner,
                                         log_file=self.log)
        self.assertEqual(captured["creationflags"],
                         0x00000200 | 0x08000000)  # group + NO_WINDOW
        self.assertEqual(captured["startupinfo"].wShowWindow, 0)
        self.assertNotIn("start_new_session", captured)

    def test_module_resolvable_from_a_desktop_like_cwd(self):
        # Simulate the shortcut clicked from the Desktop: cwd is
        # somewhere with no Visaly code; the child's env must still
        # resolve ja.web.app.
        elsewhere = Path(self.tmp.name) / "Desktop"
        elsewhere.mkdir()
        env = desktop_launch._server_env(base={
            "PATH": os.environ.get("PATH", "")})
        done = subprocess.run(
            [sys.executable, "-c",
             "import importlib.util; ""print(importlib.util.find_spec('ja.web.app').origin)"],
            cwd=str(elsewhere), env=env,
            capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("ja", done.stdout)


class StartOutcomes(LauncherCase):
    def test_early_exit_opens_nothing_and_says_plainly(self):
        result = desktop_launch.main(
            answering=lambda: False,
            starter=lambda: FakeProc(code=1),
            opener=self.opened.append, helper=FakeHelper(),
            notifier=self.notify, log_file=self.log,
            sleeper=lambda _s: None)
        self.assertFalse(result["opened"])
        self.assertEqual(result["exit_code"], 1)
        self.assertEqual(self.opened, [])
        self.assertEqual(len(self.notes), 1)
        self.assertIn("Visaly could not start", self.notes[0])
        self.assertIn(str(self.log), self.notes[0])
        diag = extension_place.diagnostics(
            profiles=[], chosen=None, helper=FakeHelper())
        self.assertIn("Times Visaly could not start: 1", diag)
        self.assertIn("exit code 1", diag)
        self.assertIn("Times Visaly opened a browser: 0", diag)

    def test_timeout_opens_nothing(self):
        result = desktop_launch.main(
            answering=lambda: False,
            starter=lambda: FakeProc(code=None),
            opener=self.opened.append, helper=FakeHelper(),
            wait_seconds=0.01, notifier=self.notify,
            log_file=self.log, sleeper=lambda _s: None)
        self.assertFalse(result["opened"])
        self.assertIn("did not answer", result["error"])
        self.assertEqual(self.opened, [])
        self.assertEqual(len(self.notes), 1)

    def test_spawn_failure_opens_nothing(self):
        def starter():
            raise OSError("no python")

        result = desktop_launch.main(
            answering=lambda: False, starter=starter,
            opener=self.opened.append, helper=FakeHelper(),
            notifier=self.notify, log_file=self.log)
        self.assertFalse(result["opened"])
        self.assertFalse(result["started_server"])
        self.assertEqual(self.opened, [])

    def test_already_running_opens_once_without_starting(self):
        started = []
        result = desktop_launch.main(
            answering=lambda: True,
            starter=lambda: started.append(1),
            opener=self.opened.append, helper=FakeHelper(),
            log_file=self.log)
        self.assertTrue(result["opened"])
        self.assertFalse(result["started_server"])
        self.assertEqual(started, [])
        self.assertEqual(len(self.opened), 1)
        self.assertIn("--profile-directory=Profile 2", self.opened[0])

    def test_started_then_answering_opens_once(self):
        answers = iter([False, False, True, True])
        result = desktop_launch.main(
            answering=lambda: next(answers),
            starter=lambda: FakeProc(code=None),
            opener=self.opened.append, helper=FakeHelper(),
            notifier=self.notify, log_file=self.log,
            sleeper=lambda _s: None)
        self.assertTrue(result["opened"])
        self.assertTrue(result["started_server"])
        self.assertEqual(len(self.opened), 1)
        self.assertEqual(self.notes, [])


class ScriptContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fix = (ROOT / "Fix and Start Visaly.cmd").read_text("utf-8")
        cls.install = (ROOT / "install.ps1").read_text("utf-8")

    def test_fix_script_verifies_shortcut_read_back(self):
        self.assertIn("Desktop button before:", self.fix)
        self.assertIn("old start file", self.fix)
        self.assertIn("Desktop button now:", self.fix)
        self.assertIn("Desktop button folder:", self.fix)
        self.assertIn(
            "PASS: desktop button points at the official launcher.",
            self.fix)
        self.assertIn(r"scripts\launch_desktop.pyw", self.fix)

    def test_fix_script_proves_http_answering(self):
        self.assertIn("Invoke-WebRequest", self.fix)
        self.assertIn("http://127.0.0.1:8765", self.fix)
        self.assertIn(
            "PASS: Visaly server is answering at "
            "http://127.0.0.1:8765.", self.fix)
        self.assertIn("visaly-launcher.log", self.fix)
        self.assertIn("Get-Content", self.fix)
        self.assertIn("-Tail 40", self.fix)
        self.assertNotIn("TcpClient", self.fix)

    def test_installer_shortcut_contract(self):
        self.assertIn(r"Scripts\pythonw.exe", self.install)
        self.assertIn(r"scripts\launch_desktop.pyw", self.install)
        self.assertIn("$link.WorkingDirectory = $root", self.install)
        self.assertIn(
            "PASS: desktop button points at the official launcher.",
            self.install)


if __name__ == "__main__":
    unittest.main()
