"""Bit 67 self-update: origin/branch/dirty/diverged refusal, offline
plain words, fast-forward apply with backup, rollback on refresh
failure, opt-in auto on launch, mode persistence."""
import json
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

from ja import selfupdate

HEAD = "a" * 40
REMOTE = "b" * 40
ORIGIN = "https://github.com/hamxa9696/muse-visaly.git"


def proc(code=0, out="", err=""):
    return subprocess.CompletedProcess([], code, out, err)


class FakeGit:
    """Scripted git: answers by the subcommand after the -c flags."""

    def __init__(self, *, head=HEAD, remote=REMOTE, branch="main",
                 origin=ORIGIN, dirty="", ancestor=True, fetch=(0, ""),
                 merge_code=0, reset_code=0):
        self.head, self.remote, self.branch = head, remote, branch
        self.origin, self.dirty, self.ancestor = origin, dirty, ancestor
        self.fetch, self.merge_code, self.reset_code = \
            fetch, merge_code, reset_code
        self.calls = []

    def __call__(self, command, **kwargs):
        args = command[command.index("-C") + 2:]
        while args and args[0] == "-c":
            args = args[2:]
        self.calls.append(args)
        if args[:2] == ["rev-parse", "HEAD"]:
            return proc(0, self.head)
        if args[:2] == ["rev-parse", "FETCH_HEAD"]:
            return proc(0, self.remote)
        if args[0] == "branch":
            return proc(0, self.branch)
        if args[:3] == ["remote", "get-url", "origin"]:
            return proc(0, self.origin)
        if args[0] == "fetch":
            return proc(self.fetch[0], "", self.fetch[1])
        if args[0] == "show":
            return proc(0, json.dumps({"build": "bit67-1"}))
        if args[:2] == ["merge-base", "--is-ancestor"]:
            return proc(0 if self.ancestor else 1)
        if args[0] == "rev-list":
            return proc(0, "3")
        if args[0] == "status":
            return proc(0, self.dirty)
        if args[0] == "merge":
            if self.merge_code == 0:
                self.head = self.remote
            return proc(self.merge_code, "", "merge failed")
        if args[0] == "reset":
            if self.reset_code == 0:
                self.head = args[-1]
            return proc(self.reset_code)
        return proc(1, "", "unexpected " + " ".join(args))


class SelfUpdate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "repo"
        (self.root / "extension").mkdir(parents=True)
        (self.root / "extension" / "build.json").write_text(
            json.dumps({"build": "bit66-1"}), "utf-8")
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, git):
        return selfupdate.check(root=self.root, folder=self.data,
                                runner=git)

    def test_available_fast_forward(self):
        found = self.check(FakeGit())
        self.assertEqual(found["state"], "available")
        self.assertTrue(found["can_apply"])
        self.assertEqual(found["behind"], 3)
        self.assertEqual(found["remote_build"], "bit67-1")
        status = selfupdate.status(folder=self.data, root=self.root)
        self.assertTrue(status["available"])
        self.assertEqual(status["mode"], "notify")

    def test_current(self):
        found = self.check(FakeGit(remote=HEAD))
        self.assertEqual(found["state"], "current")
        self.assertFalse(found["available"])

    def test_wrong_origin_branch_dirty_diverged_refuse(self):
        for git, state in [
                (FakeGit(origin="https://github.com/someone/else.git"),
                 "wrong-origin"),
                (FakeGit(branch="feature"), "wrong-branch"),
                (FakeGit(dirty=" M src/ja/web/app.py"), "local-changes"),
                (FakeGit(ancestor=False), "diverged")]:
            found = self.check(git)
            self.assertEqual(found["state"], state)
            self.assertFalse(found["can_apply"])

    def test_offline_and_auth_plain_words(self):
        found = self.check(FakeGit(
            fetch=(1, "fatal: Could not resolve host: github.com")))
        self.assertEqual(found["state"], "unreachable")
        self.assertIn("offline", found["message"])
        found = self.check(FakeGit(
            fetch=(1, "fatal: Authentication failed")))
        self.assertIn("Sign in to GitHub", found["message"])

    def _candidate_db(self):
        folder = self.data / "candidates" / "alex"
        folder.mkdir(parents=True)
        connection = sqlite3.connect(folder / "profile.db")
        connection.execute("CREATE TABLE t (x TEXT)")
        connection.execute("INSERT INTO t VALUES ('kept')")
        connection.commit()
        connection.close()
        return folder

    def test_apply_backs_up_merges_refreshes(self):
        self._candidate_db()
        git = FakeGit()
        refreshed = []
        result = selfupdate.apply(
            root=self.root, folder=self.data, runner=git,
            refresh=lambda root, runner=None:
                refreshed.append(root) or (True, "proved"))
        self.assertTrue(result["ok"], result)
        self.assertEqual(git.head, REMOTE)
        self.assertTrue(refreshed)
        backups = list((self.data / "update-backups").glob(
            "*/alex/profile.db"))
        self.assertEqual(len(backups), 1)
        state = selfupdate.status(folder=self.data, root=self.root)
        self.assertFalse(state["available"])
        self.assertTrue(state["last_result"]["ok"])

    def test_refresh_failure_rolls_back(self):
        git = FakeGit()
        result = selfupdate.apply(
            root=self.root, folder=self.data, runner=git,
            refresh=lambda root, runner=None: (False, "did not prove"))
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "rolled-back")
        self.assertEqual(git.head, HEAD)
        self.assertIn("put back exactly", result["message"])

    def test_merge_failure_changes_nothing(self):
        git = FakeGit(merge_code=1)
        result = selfupdate.apply(
            root=self.root, folder=self.data, runner=git,
            refresh=lambda root, runner=None: (True, "proved"))
        self.assertFalse(result["ok"])
        self.assertEqual(git.head, HEAD)

    def test_auto_only_when_opted_in(self):
        git = FakeGit()
        found = selfupdate.maybe_update_on_launch(
            root=self.root, folder=self.data, runner=git,
            refresh=lambda root, runner=None: (True, "proved"))
        self.assertEqual(found["state"], "available")  # notify: no apply
        self.assertEqual(git.head, HEAD)
        selfupdate.set_mode("auto", folder=self.data)
        result = selfupdate.maybe_update_on_launch(
            root=self.root, folder=self.data, runner=git,
            refresh=lambda root, runner=None: (True, "proved"))
        self.assertTrue(result["ok"])
        selfupdate.set_mode("off", folder=self.data)
        self.assertIsNone(selfupdate.maybe_update_on_launch(
            root=self.root, folder=self.data, runner=FakeGit()))
        with self.assertRaises(ValueError):
            selfupdate.set_mode("sometimes", folder=self.data)


if __name__ == "__main__":
    unittest.main()
