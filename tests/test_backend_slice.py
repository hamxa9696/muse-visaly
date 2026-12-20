"""Backend fix slice: one test (at least) per cluster, no network, no candidate data."""

import asyncio
import base64
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.error import HTTPError

from ja import db, digest, discovery, hosts, infer, library, netguard, policy, release, status
from ja import workflow
from ja.web import autofill, extract, firstrun, reset, sources, tasks, vault
from ja.writer import cloud, kb as kbmod

PUBLIC = "https://93.184.216.34"  # a public IP literal: no DNS in tests


class FakeResponse:
    def __init__(self, body, url=PUBLIC + "/x", status=200):
        self._body, self._url, self.status = body, url, status
        self.headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def geturl(self):
        return self._url

    def read(self, n=-1):
        chunk, self._body = self._body[:n], self._body[n:]
        return chunk


class NetguardTests(unittest.TestCase):  # clusters 1, 25
    def test_local_and_numeric_hosts_refused(self):
        for url in ("https://127.0.0.1/x", "https://2130706433/x", "https://0x7f000001/x",
                    "https://127.1/x", "https://localhost./x", "https://a.localhost/x",
                    "https://93.184.216.34:8443/x", "https://user@93.184.216.34/x",
                    "http://93.184.216.34/x", "https://93.184.216.34\\@evil.example/"):
            with self.assertRaises(ValueError, msg=url):
                netguard.check_public_https(url)

    def test_truncation_signalled_not_silent(self):
        opener = lambda req, timeout=None: FakeResponse(b"x" * 100)  # noqa: E731
        with self.assertRaises(netguard.TruncatedError):
            netguard.fetch_bytes(PUBLIC + "/x", limit=10, opener=opener)
        _final, body = netguard.fetch_bytes(PUBLIC + "/x", limit=10, opener=opener,
                                            allow_truncate=True)
        self.assertEqual(b"x" * 10, body)

    def test_redirect_rechecked_and_credentials_stripped(self):
        handler = netguard._GuardedRedirect()
        request = urllib.request.Request(
            PUBLIC + "/x", headers={"Authorization": "Bearer s", "Cookie": "a=b"})
        with self.assertRaises(HTTPError):
            handler.redirect_request(request, None, 302, "Found", {},
                                     "https://127.0.0.1/admin")
        moved = handler.redirect_request(request, None, 302, "Found", {},
                                         "https://8.8.8.8/y")
        names = {k.lower() for k in moved.headers}
        self.assertNotIn("authorization", names)
        self.assertNotIn("cookie", names)

    def test_local_endpoint_port_and_path(self):
        self.assertEqual("http://127.0.0.1:11434",
                         netguard.local_endpoint("http://127.0.0.1:11434/"))
        for bad in ("http://127.0.0.1:99999", "http://127.0.0.1:11434/api?x=1",
                    "http://127.0.0.1@evil.example", "http://evil.example:11434",
                    "http://localhost:0"):
            with self.assertRaises(ValueError, msg=bad):
                netguard.local_endpoint(bad)

    def test_sources_fetch_goes_through_netguard(self):
        with mock.patch.object(sources.netguard, "fetch_bytes",
                               return_value=(PUBLIC, b"{}")) as fetch:
            self.assertEqual("{}", sources.fetch(PUBLIC + "/jobs"))
        self.assertEqual(sources.MAX_BYTES, fetch.call_args.kwargs["limit"])
        with self.assertRaises(ValueError):  # eures only ever posts to europa.eu
            sources.eures_post({}, url="https://93.184.216.34/x")

    def test_discovery_read_url_and_safe_url(self):
        with mock.patch.object(discovery.netguard, "fetch_response",
                               return_value=(PUBLIC, 200, {}, b'{"jobs": []}')):
            code, _headers, data = discovery.read_url(PUBLIC + "/board", None)
        self.assertEqual((200, {"jobs": []}), (code, data))
        for bad in ("https://127.0.0.1/apply", "https://2130706433/apply"):
            with self.assertRaises(ValueError):
                discovery.safe_url(bad)


class ReleaseDbTests(unittest.TestCase):  # clusters 2, 3, 5
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name) / "candidate"
        self.folder.mkdir(parents=True)

    def _db(self, folder, version, rows=()):
        folder.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(folder / "profile.db")
        connection.execute("CREATE TABLE t (x TEXT)")
        for row in rows:
            connection.execute("INSERT INTO t VALUES (?)", (row,))
        connection.execute(f"PRAGMA user_version = {version}")
        connection.commit()
        connection.close()

    def test_restore_over_corrupt_db_keeps_raw_copy(self):
        with db.transaction(self.folder, create=True):
            pass
        backups = release.list_backups(self.folder)
        # make a verified backup of a healthy copy, then corrupt the live db
        healthy = Path(self.tmp.name) / "healthy"
        self._db(healthy, db.SCHEMA_VERSION, rows=["good"])
        healthy_con = sqlite3.connect(healthy / "profile.db")
        try:
            backup = db.backup_database(
                healthy_con, self.folder,
                db.SCHEMA_VERSION, db.SCHEMA_VERSION)
        finally:
            healthy_con.close()  # Windows: an open db cannot be deleted
        (self.folder / "profile.db").write_bytes(b"not a database at all" * 50)
        result = release.restore(self.folder, backup)
        self.assertTrue(result)
        kept = list((self.folder / "backups").glob("profile-corrupt-pre-restore-*.db"))
        self.assertEqual(1, len(kept))
        self.assertIn(b"not a database", kept[0].read_bytes())
        connection = sqlite3.connect(self.folder / "profile.db")
        self.assertEqual([("good",)], connection.execute("SELECT x FROM t").fetchall())
        connection.close()
        self.assertEqual([], backups)  # sanity: list before was empty

    def test_restore_prune_cannot_delete_source_and_sidecar_renamed(self):
        self._db(self.folder, db.SCHEMA_VERSION, rows=["live"])
        backups_dir = self.folder / "backups"
        backups_dir.mkdir()
        # five old backups so pruning runs; the source is the oldest
        live_con = sqlite3.connect(self.folder / "profile.db")
        try:
            source = db.backup_database(live_con, self.folder,
                                        db.SCHEMA_VERSION, db.SCHEMA_VERSION)
        finally:
            live_con.close()  # Windows: restore cannot replace an open db
        for n in range(5):
            (backups_dir / f"profile-v1-before-v2-2020010{n}-000000.db").write_bytes(b"x")
            (backups_dir / f"profile-v1-before-v2-2020010{n}-000000.json").write_text("{}")
        release.restore(self.folder, source)
        kept = list(backups_dir.glob("*pre-restore-before-v*.db"))
        self.assertEqual(1, len(kept))
        sidecar = kept[0].with_suffix(".json")
        self.assertTrue(sidecar.is_file())
        self.assertEqual(kept[0].name, json.loads(sidecar.read_text())["file"])

    def test_migration_rereads_version_under_lock(self):
        with db.transaction(self.folder, create=True):
            pass
        connection = sqlite3.connect(self.folder / "profile.db")
        connection.execute("CREATE TABLE t (x TEXT)")
        connection.execute("INSERT INTO t VALUES ('keep')")
        connection.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION - 1}")
        connection.commit()
        connection.close()
        with db.transaction(self.folder) as connection:
            self.assertEqual(db.SCHEMA_VERSION,
                             connection.execute("PRAGMA user_version").fetchone()[0])
            self.assertEqual([("keep",)], [tuple(r) for r in
                             connection.execute("SELECT x FROM t").fetchall()])
        self.assertEqual(1, len(release.list_backups(self.folder)))
        with db.transaction(self.folder):  # second open: no re-migration, no new backup
            pass
        self.assertEqual(1, len(release.list_backups(self.folder)))


class InferTests(unittest.TestCase):  # clusters 4, 7
    def test_valid_permit_wins_whichever_order(self):
        facts = infer._clean_facts({
            "citizenships": [], "target_countries": ["GB"],
            "permits": [
                {"country": "GB", "kind": "visitor", "expiry": "2030-01-01",
                 "work_allowed": False},
                {"country": "GB", "kind": "work permit", "expiry": "2020-01-01",
                 "work_allowed": True},
                {"country": "GB", "kind": "work permit", "expiry": "2031-01-01",
                 "work_allowed": "false"},  # a string is not a yes
                {"country": "GB", "kind": "work permit", "expiry": "2029-01-01",
                 "work_allowed": True},
            ]})
        matrix = infer.work_matrix(facts, today=datetime(2026, 1, 1).date())
        self.assertTrue(matrix["GB"]["authorised"])
        self.assertFalse(matrix["GB"]["needs_sponsorship"])

    def test_override_usable_and_fingerprint_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            infer.record_facts(folder, {
                "citizenships": ["PK"], "residence_country": "PK",
                "target_countries": ["GB"], "no_permits_elsewhere": True})
            before = infer.state(folder)
            key = next(i["key"] for i in before["inferences"]
                       if i["key"].startswith("needs_sponsorship"))
            infer.override(folder, key, False)
            after = infer.state(folder)
            item = next(i for i in after["inferences"] if i["key"] == key)
            self.assertFalse(item["value"])
            self.assertTrue(item["confirmed"])  # the candidate's own correction
            self.assertNotEqual(
                next(i["fingerprint"] for i in before["inferences"] if i["key"] == key),
                item["fingerprint"])
            with self.assertRaises(ValueError):  # a bool cannot become text
                infer.override(folder, key, "maybe")


class StatusTests(unittest.TestCase):  # cluster 8
    def test_unknown_and_blocked_never_read_filled_or_waiting(self):
        self.assertEqual("left-for-you", status.derive({"state": "mystery"})["state"])
        self.assertEqual("left-for-you", status.derive({})["state"])
        blocked = {"state": "done", "ok": True,
                   "ledger": {"filled_ok": True, "required_unaccounted": ["notice"]}}
        self.assertNotEqual("filled-check", status.derive(blocked)["state"])
        parked = status.derive({"state": "waiting_ai"},
                               parked=[{"label": "Notice period"}] * 3, waiting_ai=2)
        self.assertEqual("left-for-you", parked["state"])
        self.assertEqual(3, parked["parked_count"])  # duplicates still count
        unready = status.derive({"state": "done", "ledger": {}},
                                trust={"ready": False, "blockers": []})
        self.assertNotEqual("filled-check", unready["state"])


class NormalizeTests(unittest.TestCase):  # cluster 9
    def test_one_bad_row_does_not_lose_the_board(self):
        seed = SimpleNamespace(adapter="lever")
        self.assertIsNone(discovery.normalize(seed, "not a dict"))
        with self.assertRaises(ValueError):  # fetch_batches guards per row
            discovery.normalize(seed, {"categories": "x"})
        rows = sources.arbeitnow_rows(
            {"data": [{"slug": "a1", "title": "A", "company_name": "B", "url": PUBLIC + "/1",
                       "tags": "oops", "description": 5}, "junk", None]}, "", set())
        self.assertEqual(1, len(rows))
        self.assertIsNone(sources.vacancy("s", "b", 1, "", "Co", "", "", PUBLIC))
        self.assertIsNone(sources.s1_vacancy({"url": "//evil.example/x", "title": "T"}))


class CloudWriterTests(unittest.TestCase):  # cluster 10
    def test_no_positional_guessing(self):
        items = [{"job_id": "a"}, {"job_id": "b"}]
        answer = {"applications": [{"job_id": "b", "letter": "for b"},
                                   {"job_id": "wrong", "letter": "for nobody"},
                                   {"letter": "no id"}]}
        found = cloud.by_job(answer, items)
        self.assertEqual({"b"}, set(found))
        duplicated = {"applications": [{"job_id": "a", "letter": "one"},
                                       {"job_id": "a", "letter": "two"}]}
        self.assertEqual({}, cloud.by_job(duplicated, items))


class AutofillTests(unittest.TestCase):  # cluster 11
    DOCS = "Alex Example\nBristol, United Kingdom\nLanguages: English (C1)\n" \
           "7 years of project delivery.\nFull UK driving licence."

    def test_evidence_must_contain_the_value(self):
        kept = autofill.check_details({
            "country": "GB", "quotes": {"country": "Bristol, United Kingdom"},
            "languages": {"en": "C2", "fr": "C1"},
            "years_experience": 7, "driving_licence": True,
            "role_families": "project_delivery"}, {"cv": self.DOCS})
        self.assertEqual("GB", kept.get("country"))
        self.assertEqual({"en": "C1"}, kept.get("languages"))  # capped, French unshown
        invented = autofill.check_details(
            {"country": "FR", "quotes": {"country": "Bristol, United Kingdom"}},
            {"cv": self.DOCS})
        self.assertNotIn("country", invented)  # a real quote, an invented value
        self.assertFalse(autofill._licence_evidence(
            "A full driving licence is required for this role."))
        self.assertFalse(autofill._licence_evidence("No driving licence."))

    def test_salary_validation(self):
        good = {"estimates": [{"country": "GB", "currency": "GBP", "low": 4,
                               "typical": 5, "high": 6}],
                "floor": {"USD": 4}, "sources": ["x"]}
        autofill.check_salary(good, {"GB"})
        for bad in ({**good, "estimates": []},  # every target needs an estimate
                    {**good, "estimates": good["estimates"] * 2},  # duplicate
                    {**good, "floor": {"USD": -1}},
                    {**good, "floor": {"USD": True}}):
            with self.assertRaises(ValueError):
                autofill.check_salary(bad, {"GB"})

    def test_standing_per_country_sponsorship(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            goals = {"target_countries": ["GB", "CA"],
                     "needs_sponsorship": {"GB": False, "CA": True}}  # no default
            with mock.patch("ja.web.firstrun._answers", return_value=goals):
                out = autofill.standing(folder)
            self.assertFalse(out["needs_sponsorship.GB"])
            self.assertTrue(out["needs_sponsorship.CA"])


class KbTests(unittest.TestCase):  # clusters 12, 13
    def _kb(self):
        return {"facts": [{"id": "f1", "text": "Ran projects", "confirmed": True},
                          {"id": "f2", "text": "Extra", "confirmed": False}],
                "stories": [{"id": "s1", "text": "Story", "confirmed": True}],
                "answers": {}, "gaps": [], "current_title": "Coordinator"}

    def test_digest_verified_and_unconfirmed_facts_filtered(self):
        kb = self._kb()
        kb["confirmed"] = {"digest": kbmod.content_digest(kb), "at": "2026-01-01"}
        out = kbmod.confirmed_only(kb)
        self.assertEqual(["f1"], [f["id"] for f in out["facts"]])
        kb["facts"][0]["text"] = "Tampered after confirming"
        with self.assertRaisesRegex(ValueError, "KB_UNCONFIRMED"):
            kbmod.confirmed_only(kb)

    def test_corrupt_kb_yaml_shapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "writer").mkdir()
            (folder / "writer" / "kb.yaml").write_text("facts: [unclosed", "utf-8")
            self.assertEqual("missing", firstrun.knowledge_state(folder))
            (folder / "writer" / "kb.yaml").write_text("- just\n- a list\n", "utf-8")
            self.assertEqual("missing", firstrun.knowledge_state(folder))
            (folder / "writer" / "kb.yaml").write_text(
                "facts: notalist\nconfirmed: yes\n", "utf-8")
            self.assertEqual("unconfirmed", firstrun.knowledge_state(folder))


class HostsTests(unittest.TestCase):  # cluster 14
    def test_prompt_on_stdin_every_platform_and_vision(self):
        with mock.patch.object(sys, "platform", "darwin"):
            args, stdin = hosts.by_stdin(
                ["claude", "-p", "PROMPT", "--tools", ""], "PROMPT")
        self.assertNotIn("PROMPT", args)
        self.assertEqual("PROMPT", stdin)
        seen = {}

        def fake_run(args, **kwargs):
            seen.update(args=args, **kwargs)
            return subprocess.CompletedProcess(
                args, 0, stderr="",
                stdout=json.dumps({'result': json.dumps({'kind': 'choice'})}))

        with mock.patch.object(hosts, "binary", return_value="/bin/claude"), \
                mock.patch.object(hosts, "_run", side_effect=fake_run):
            hosts.invoke_vision("claude", "look closely", b"\x89PNG")
        self.assertNotIn("look closely", " ".join(seen["args"]))
        self.assertIn("look closely", seen["input_text"])

    def test_oserror_becomes_host_error_and_output_bounded(self):
        config = {"limits": {"limit_markers": [], "timeout_seconds": 5},
                  "hosts": {"claude": {"small": {}}}}
        with mock.patch.object(hosts, "binary", return_value="/no/such/claude"):
            with self.assertRaises(hosts.HostError):
                hosts.invoke("claude", "small", "hi", config)
        done = hosts._run([sys.executable, "-c",
                           "import sys; sys.stdout.write('x' * 100000)"],
                          timeout=10, cwd=".", env=dict(os.environ))
        self.assertLessEqual(len(done.stdout), hosts.MAX_STDOUT)


class PolicyConsentTests(unittest.TestCase):  # cluster 15
    def test_consent_must_be_exact(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for bad in ("false", 1, None):
                with self.assertRaises(ValueError):
                    policy.set_submission(folder, "auto", consent=bad)
            policy.set_submission(folder, "auto", consent=True)
            self.assertTrue(policy.auto_submit_enabled(folder))
            data = policy.load(folder)
            data["submission"]["consent_text"] = "sure whatever"
            (folder / "policy.json").write_text(json.dumps(data), "utf-8") \
                if (folder / "policy.json").exists() else None
            with self.assertRaises(ValueError):
                policy.load(folder)


class TasksTests(unittest.TestCase):  # cluster 16
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"JA_DATA_HOME": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        firstrun.start("Alex Example", "alex@example.com")

    def test_dedupe_by_payload_and_truthful_cancel(self):
        first = tasks.add("search", "x", {"query": "one"})
        self.assertEqual(first, tasks.add("search", "x", {"query": "one"}))
        other = tasks.add("search", "x", {"query": "two"})
        self.assertNotEqual(first, other)
        self.assertTrue(tasks.cancel(first)["cancelled"])
        self.assertFalse(tasks.cancel(first)["cancelled"])  # already cancelled
        self.assertFalse(tasks.cancel("W-nope")["cancelled"])
        tasks._update(first, status="done")  # cannot resurrect a cancelled task
        row = next(t for t in tasks.listing() if t["id"] == first)
        self.assertEqual("cancelled", row["status"])

    def test_child_timeout_kills_tree(self):
        with self.assertRaisesRegex(RuntimeError, "ran for over"):
            tasks._child("W-x", ["http.server", "0", "--bind", "127.0.0.1"],
                         lambda _msg: None, model=False, timeout=1)


class ResetTests(unittest.TestCase):  # cluster 17
    def test_tables_cleared_and_backup_collision(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with db.transaction(folder, create=True) as connection:
                connection.execute(
                    "INSERT INTO fill_sessions(app_id, state, url, "
                    "created_at, updated_at, expires_at) "
                    "VALUES ('a1', 'done', 'https://example.com', "
                    "'2026-01-01', '2026-01-01', '2026-01-02')")
            first = reset.reset(folder)
            second = reset.reset(folder)  # same second: a second copy, not a merge
            self.assertNotEqual(first["backup"], second["backup"])
            self.assertTrue(Path(first["backup"]).is_dir())
            self.assertTrue(Path(second["backup"]).is_dir())
            with db.transaction(folder) as connection:
                self.assertEqual(0, connection.execute(
                    "SELECT COUNT(*) FROM fill_sessions").fetchone()[0])


class LibraryVaultTests(unittest.TestCase):  # clusters 18, 19
    def test_library_never_follows_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder, outside = Path(tmp) / "cand", Path(tmp) / "outside"
            folder.mkdir()
            outside.mkdir()
            (outside / "secret.txt").write_text("secret")
            root = folder / library.ROOT
            root.mkdir()
            (root / "link.txt").symlink_to(outside / "secret.txt")
            (root / "real.txt").write_text("real")
            names = [f["name"] for f in library.listing(folder, "")["files"]]
            self.assertEqual(["real.txt"], names)
            with self.assertRaises(ValueError):
                library.file_path(folder, "link.txt")

    def test_vault_windows_names_and_collision(self):
        self.assertEqual("cv.pdf", vault._clean_name(r"C:\fakepath\cv.pdf"))
        self.assertEqual("evil.pdf", vault._clean_name(r"..\evil.pdf"))
        for bad in ("CON.pdf", "cv.pdf:evil", "cv.pdf ", "cv.pdf.",
                    "a" * 250 + ".pdf"):
            with self.assertRaises(ValueError, msg=bad):
                vault._clean_name(bad)


class VaultCollisionTests(unittest.TestCase):  # cluster 19
    def test_collision_exhaustion_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = mock.patch.dict(os.environ, {"JA_DATA_HOME": tmp, "JA_NO_NOTIFY": "1"})
            env.start()
            self.addCleanup(env.stop)
            with mock.patch.object(hosts, "available",
                                   return_value={"codex": True, "claude": False}):
                firstrun.start("Alex Example", "alex@example.com")
            sources_dir = vault._sources()
            sources_dir.mkdir(parents=True, exist_ok=True)
            (sources_dir / "cv.txt").write_text("original", "utf-8")
            for n in range(2, 500):
                (sources_dir / f"cv ({n}).txt").write_text(f"copy {n}", "utf-8")
            result = vault.upload(r"C:\fakepath\cv.txt",
                         base64.b64encode(b"a different document").decode())
            self.assertNotIn(result["name"], {"cv.txt"} |
                             {f"cv ({n}).txt" for n in range(2, 500)})
            self.assertEqual("original", (sources_dir / "cv.txt").read_text("utf-8"))
            self.assertEqual("a different document",
                             (sources_dir / result["name"]).read_text("utf-8"))

    def test_windows_kill_tree_uses_taskkill(self):
        child = SimpleNamespace(pid=4242, poll=lambda: None, wait=lambda timeout=None: 0)
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch("subprocess.run") as run:
            tasks._kill_tree(child)
        self.assertEqual(["taskkill", "/PID", "4242", "/T", "/F"], run.call_args[0][0])


class WorkflowDigestTests(unittest.TestCase):  # clusters 20, 21
    def test_reconfirm_reactivates(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with db.transaction(folder, create=True) as connection:
                for fingerprint in ("one", "two"):
                    connection.execute(
                        "INSERT INTO profile_revisions(digest, profile_json) "
                        "VALUES (?, '{}')", (fingerprint,))
                workflow.confirm(connection, "one")
                workflow.confirm(connection, "two")
                workflow.confirm(connection, "one")  # re-confirming reactivates
                active = workflow.confirmed_profile(connection)
            self.assertEqual("one", active["digest"])

    def test_digest_clears_fingerprints_and_bounds_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            now = datetime.now()
            with db.transaction(folder, create=True) as connection:
                connection.execute(
                    "INSERT INTO run_events(at, kind, ref, detail) VALUES (?, ?, ?, ?)",
                    ((now + timedelta(days=1)).isoformat(timespec="seconds"),
                     "daily_done", None, json.dumps({"prepared": 9})))
                connection.execute(
                    "INSERT INTO run_events(at, kind, ref, detail) VALUES (?, ?, ?, ?)",
                    (now.isoformat(timespec="seconds"), "daily_done", None, "{corrupt"))
            data = digest.collect(folder, now - timedelta(hours=1), now)
            self.assertEqual(0, data["prepared"])  # future + corrupt rows excluded
            digest.build(folder, now=now)
            with db.transaction(folder) as connection:
                rows = connection.execute(
                    "SELECT detail FROM run_events WHERE kind='digest_status'").fetchall()
            self.assertTrue(rows)  # recorded even when the fingerprint set is empty


class SameNameTests(unittest.TestCase):  # clusters 13, 15, 23
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"JA_DATA_HOME": self.tmp.name,
                                           "JA_NO_NOTIFY": "1"})
        env.start()
        self.addCleanup(env.stop)
        with mock.patch.object(hosts, "available",
                               return_value={"codex": True, "claude": False}):
            pass

    def test_same_name_different_email_not_merged(self):
        with mock.patch.object(hosts, "available",
                               return_value={"codex": True, "claude": False}):
            first = firstrun.start("Alex Example", "alex@example.com")
            firstrun.answers({"city": "Bristol", "target_countries": ["GB"],
                              "role_families": ["project_delivery"],
                              "languages": [{"code": "en", "level": "C1"}]})
            second = firstrun.start("Alex Example", "other@example.com")
            again = firstrun.start("Alex Example", "alex@example.com")
        self.assertEqual("alex-example", first["candidate"])
        self.assertEqual("alex-example-2", second["candidate"])
        self.assertEqual("alex-example", again["candidate"])

    def test_privacy_notices_default_off(self):
        with mock.patch.object(hosts, "available",
                               return_value={"codex": True, "claude": False}):
            firstrun.start("Alex Example", "alex@example.com")
            firstrun.answers({"city": "Bristol", "target_countries": ["GB"],
                              "role_families": ["project_delivery"],
                              "languages": [{"code": "en", "level": "C1"}],
                              "accept_privacy_notices": "false"})
            _name, folder = firstrun.current()
            saved = firstrun._answers(folder)
        self.assertFalse(saved["accept_privacy_notices"])
        with self.assertRaises(ValueError):
            firstrun.sending("yes")  # only an explicit True consents


class ExtractTests(unittest.TestCase):  # cluster 24
    def test_fallbacks_and_checked_shapes(self):
        with mock.patch.object(extract, "cloud_host", side_effect=RuntimeError("x")), \
                mock.patch.object(extract, "provider", side_effect=ValueError("x")):
            self.assertEqual({}, extract.read_ad("prompt"))
        fields = extract.checked(
            {"requirements": "notalist", "english_only": True,
             "accepts_english": False, "reference": "ab"},
            "reference ab here", "")
        self.assertTrue(fields["accepts_english"])
        self.assertNotIn("reference", fields)  # too short to be a reference
        self.assertEqual({"requirements": []}, extract.checked("junk", None, None))


class AppTests(unittest.TestCase):  # clusters 6, 22, 26
    def _call_middleware(self, chunks, headers=None):
        from ja.web import app

        async def stream():
            for chunk in chunks:
                yield chunk

        async def call_next(_request):
            from fastapi.responses import JSONResponse

            return JSONResponse({"ok": True})

        request = SimpleNamespace(
            method="POST", headers={"host": "127.0.0.1:8765", "x-visaly-app": "1",
                                    **(headers or {})},
            stream=stream, url=SimpleNamespace(path="/api/documents"))
        return asyncio.run(app.local_only(request, call_next))

    def test_chunked_body_cap_and_negative_length(self):
        from ja.web import app

        with mock.patch.object(app, "MAX_BODY", 10):
            self.assertEqual(413, self._call_middleware([b"x" * 6, b"y" * 6]).status_code)
            self.assertEqual(200, self._call_middleware([b"{}"]).status_code)
        self.assertEqual(413, self._call_middleware(
            [b"{}"], {"content-length": "-5"}).status_code)

    def test_jobs_pagination_and_malformed_vacancy(self):
        from ja.web import app

        row = {"id": "v1", "vacancy_json": "{corrupt", "board": "b",
               "first_seen": "2026-01-01", "last_seen": "2026-01-02"}
        self.assertIsNone(app._parsed(row))
        card = app._build_card(
            row, {"title": 5, "company": None, "sponsorship": "x",
                  "structured_location": "y", "board_size": "big",
                  "jobbank": "z", "remote": "false", "description": None},
            {})
        self.assertEqual("", card["title"])
        self.assertFalse(card["remote"])

    def test_file_routes_containment_and_media(self):
        from ja.web import app

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app1").mkdir()
            (root / "app1" / "cv.pdf").write_bytes(b"%PDF")
            (root / "app1" / "evil.html").write_text("<script>1</script>")
            (root / "outside.txt").write_text("secret")
            (root / "app1" / "link.pdf").symlink_to(root / "outside.txt")
            self.assertIsNotNone(app._safe_file(root, "app1", "cv.pdf"))
            self.assertIsNone(app._safe_file(root, "app1", "link.pdf"))
            self.assertIsNone(app._safe_file(root, "..", "outside.txt"))
            self.assertIsNone(app._safe_file(root, "app1", r"..\outside.txt"))
            response = app._serve_file(root / "app1" / "evil.html")
            self.assertEqual("application/octet-stream", response.media_type)
            self.assertIn("attachment",
                          response.headers["content-disposition"])


if __name__ == "__main__":
    unittest.main()
