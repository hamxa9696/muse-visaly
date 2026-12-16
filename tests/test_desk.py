"""The Application desk's Working on now band: each job of a running batch, once, with its step."""

import contextlib
import json
import sqlite3
import unittest
from unittest import mock

from ja.web import desk


def tasks_db(rows):
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("CREATE TABLE web_tasks (id TEXT, kind TEXT, ref TEXT, payload_json TEXT, "
                       "status TEXT, progress TEXT, result_json TEXT, error TEXT, created_at TEXT, "
                       "started_at TEXT, finished_at TEXT)")
    connection.executemany("INSERT INTO web_tasks (id, kind, ref, payload_json, status, progress, "
                           "created_at, started_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)

    @contextlib.contextmanager
    def db():
        yield connection
    return db


def item(n, stage="writing"):
    return {"vacancy_id": f"V-{n}", "job_id": f"J-{n}", "app_id": None, "task_id": f"W-{n}",
            "stage": stage, "country": "GB", "title": f"Role {n}", "company": f"Northwind {n}",
            "url": "https://example.com", "documents": [], "at": "2026-12-14T16:04:54+00:00"}


class WorkingNowTests(unittest.TestCase):
    def view(self, items, rows):
        run = {"status": "running", "batch": 2, "items": items}
        with mock.patch.object(desk.campaign, "status", return_value={"run": run}), \
                mock.patch.object(desk.autopilot, "status",
                                  return_value={"retry_next_run": [], "needs_you": []}), \
                mock.patch.object(desk.state, "db", tasks_db(rows)), \
                mock.patch.object(desk, "_sent", return_value=[]), \
                mock.patch.object(desk.autopilot, "_who", return_value={}):
            return desk.view()

    def test_a_write_is_shown_once_with_its_job(self):
        # a write task names its job (J-...), not its vacancy, and has no application yet: it
        # was shown nameless as "Reading a job ad", and its job a second time as Next in line
        items = [item(1), item(2)]
        rows = [(f"W-{n}", "write", f"J-{n}", json.dumps({}), "running", f"Writing the CV {n}",
                 "2026-12-14T16:04:54+00:00", "2026-12-14T16:04:54+00:00") for n in (1, 2)]
        now = self.view(items, rows)["now"]
        self.assertEqual(["Northwind 1", "Northwind 2"], [row["company"] for row in now])
        self.assertEqual(["Role 1", "Role 2"], [row["title"] for row in now])
        self.assertEqual({"working"}, {row["code"] for row in now})
        self.assertEqual({"write"}, {row["step"] for row in now})

    def test_a_job_between_two_steps_is_next_in_line(self):
        now = self.view([item(3)], [])["now"]
        self.assertEqual([("Northwind 3", "queued")], [(row["company"], row["code"]) for row in now])


if __name__ == "__main__":
    unittest.main()
