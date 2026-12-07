"""Run from backend/: python -m unittest discover -s tests"""
import asyncio
from contextlib import contextmanager
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_tmp = tempfile.TemporaryDirectory()
os.environ["STUDY_DB_PATH"] = str(Path(_tmp.name) / "main.db")
os.environ["STUDY_DATA_DIR"] = str(Path(_tmp.name) / "data")
# These tests run on SQLite. Keep any Postgres URL for test_postgres_setup.py before blanking it.
os.environ.setdefault("STUDYFLOW_TEST_DATABASE_URL", os.environ.get("DATABASE_URL", ""))
os.environ["DATABASE_URL"] = ""

from fastapi import HTTPException  # noqa: E402

from app import main  # noqa: E402


class Collision(Exception):
    """Stands in for psycopg's duplicate-object errors."""


class SetupRetryTests(unittest.TestCase):
    def setUp(self):
        patches = [mock.patch.object(main, "_setup_conflicts", return_value=(Collision,)),
                   mock.patch.object(main.time, "sleep")]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_collision_is_retried_and_logged_as_a_warning(self):
        with mock.patch.object(main, "_create_workspace", side_effect=[Collision(), None]) as create, \
                self.assertLogs("studyflow", "WARNING"):
            main.initialize("ws_a")
        self.assertEqual(create.call_count, 2)

    def test_retries_stop_after_three_attempts(self):
        with mock.patch.object(main, "_create_workspace", side_effect=Collision()) as create, \
                self.assertLogs("studyflow", "WARNING"):
            with self.assertRaises(Collision):
                main.initialize("ws_a")
        self.assertEqual(create.call_count, 3)

    def test_other_errors_are_not_retried(self):
        with mock.patch.object(main, "_create_workspace", side_effect=ValueError()) as create:
            with self.assertRaises(ValueError):
                main.initialize("ws_a")
        self.assertEqual(create.call_count, 1)


def asgi_get(path, headers):
    """Send one GET through the whole app (CORS included) without a test client."""
    sent = []
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
             "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
             "root_path": "", "client": ("127.0.0.1", 50000), "server": ("testserver", 80),
             "headers": [(name.encode(), value.encode()) for name, value in headers.items()]}

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(main.app(scope, receive, send))
    start = next(message for message in sent if message["type"] == "http.response.start")
    return start["status"], {name.decode(): value.decode() for name, value in start["headers"]}


class ServerErrorTests(unittest.TestCase):
    def test_unhandled_error_is_logged_and_still_carries_cors_headers(self):
        origin = main.ALLOWED_ORIGINS[0]
        with mock.patch.object(main, "_workspace_db", side_effect=RuntimeError("boom")), \
                self.assertLogs("studyflow", "ERROR") as logs:
            status, headers = asgi_get("/api/tasks", {"origin": origin, "x-workspace": "c" * 32})
        self.assertEqual(status, 500)
        self.assertEqual(headers.get("access-control-allow-origin"), origin)
        self.assertIn("RuntimeError: boom", "\n".join(logs.output))


class ClaimTests(unittest.TestCase):
    def claim(self, user, workspace):
        token = main.current_user.set(user)
        try:
            return main.claim_workspace(SimpleNamespace(headers={"x-workspace": workspace}))
        finally:
            main.current_user.reset(token)

    def test_claims_save_once_and_refuse_someone_elses_plan(self):
        mine, other = "d" * 32, "e" * 32
        self.assertEqual(self.claim("user-d", mine), {"workspace": mine, "switched": False, "created": True, "existing": False})
        self.assertEqual(self.claim("user-d", other), {"workspace": mine, "switched": True})
        with self.assertRaises(HTTPException) as refused:
            self.claim("user-e", mine)
        self.assertEqual(refused.exception.status_code, 409)

    def test_a_claim_says_when_the_browser_already_had_a_plan(self):
        had = "f1" * 16
        main._workspace_db(had, "198.51.100.71")
        self.assertTrue(self.claim("user-had", had)["existing"])

    def test_a_claim_that_loses_a_race_reads_the_winner(self):
        # Both checks miss, as if another request inserted between them and the INSERT.
        workspace = "f" * 32
        self.claim("user-f", workspace)
        real = main._accounts

        @contextmanager
        def racing():
            with real() as db:
                original = db.execute

                def execute(sql, params=()):
                    if sql.startswith("SELECT") and not getattr(execute, "inserted", False):
                        return original("SELECT NULL WHERE 0", ())
                    execute.inserted = execute.inserted or sql.startswith("INSERT")
                    return original(sql, params)
                execute.inserted = False
                yield SimpleNamespace(execute=execute)

        with mock.patch.object(main, "_accounts", racing):
            self.assertEqual(self.claim("user-f", "0" * 32), {"workspace": workspace, "switched": True})
            with self.assertRaises(HTTPException) as refused:
                self.claim("user-g", workspace)
        self.assertEqual(refused.exception.status_code, 409)


class WorkspaceTests(unittest.TestCase):
    def count(self, path, table):
        with main.database(path) as db:
            return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_setup_seeds_once_even_when_run_again(self):
        path = Path(_tmp.name) / "seed.db"
        main.initialize(path)
        first = self.count(path, "study_tasks")
        main.initialize(path)
        self.assertGreater(first, 0)
        self.assertEqual(self.count(path, "study_tasks"), first)

    def test_each_browser_gets_its_own_workspace(self):
        one = main._workspace_db("a" * 32)
        two = main._workspace_db("b" * 32)
        self.assertNotEqual(one, two)
        with main.database(one) as db:
            db.execute("INSERT INTO study_tasks(title,subject,due_date,estimated_minutes,completed,created_at) "
                       "VALUES(?,?,?,?,0,?)", ("Only mine", "Test", date.today().isoformat(), 10, "now"))
        self.assertEqual(self.count(one, "study_tasks"), self.count(two, "study_tasks") + 1)

    def test_rate_limit_blocks_after_the_limit(self):
        with mock.patch.object(main, "RATE_LIMIT_PER_MINUTE", 2):
            results = [main._rate_limited("203.0.113.9") for _ in range(3)]
        self.assertEqual(results, [False, False, True])


class WorkspaceFloodTests(unittest.TestCase):
    """One visitor must not be able to take every workspace and shut new people out."""

    def setUp(self):
        self.addCleanup(main._seen.clear)

    def new_id(self, n):
        return f"{n:032x}"

    def test_a_network_can_start_only_a_few_new_workspaces_a_day(self):
        with mock.patch.object(main, "NEW_WORKSPACES_PER_IP_PER_DAY", 2):
            main._workspace_db(self.new_id(0xA1), "198.51.100.1")
            main._workspace_db(self.new_id(0xA2), "198.51.100.1")
            with self.assertRaises(main.TooManyNewWorkspaces):
                main._workspace_db(self.new_id(0xA3), "198.51.100.1")
            # Opening an existing workspace is never limited, and other networks are unaffected.
            self.assertIsNotNone(main._workspace_db(self.new_id(0xA1), "198.51.100.1"))
            self.assertIsNotNone(main._workspace_db(self.new_id(0xA4), "198.51.100.2"))

    def age(self, workspace, days):
        old = main._iso(main.datetime.now(main.timezone.utc) - main.timedelta(days=days))
        with main._accounts() as db:
            db.execute("UPDATE workspace_log SET last_seen=?, created_at=? WHERE workspace=?", (old, old, workspace))

    def test_when_full_idle_unsaved_workspaces_make_room_but_saved_ones_stay(self):
        idle, saved = self.new_id(0xB1), self.new_id(0xB2)
        main._workspace_db(idle, "198.51.100.3")
        main._workspace_db(saved, "198.51.100.3")
        with main._accounts() as db:
            db.execute("INSERT INTO accounts(user_id,workspace,created_at) VALUES(?,?,?)", ("owner-b2", saved, "now"))
        self.age(idle, 60)
        self.age(saved, 60)
        full = main._workspace_count()
        with mock.patch.object(main, "MAX_WORKSPACES", full):
            self.assertIsNotNone(main._workspace_db(self.new_id(0xB3), "198.51.100.4"))
        self.assertFalse(main._workspace_exists(idle))
        self.assertTrue(main._workspace_exists(saved))

    def test_when_full_of_recent_workspaces_new_visitors_wait(self):
        main._workspace_db(self.new_id(0xC1), "198.51.100.5")
        with mock.patch.object(main, "MAX_WORKSPACES", main._workspace_count()):
            self.assertIsNone(main._workspace_db(self.new_id(0xC2), "198.51.100.6"))
        self.assertTrue(main._workspace_exists(self.new_id(0xC1)))

    def test_plans_that_existed_before_the_log_do_not_use_up_todays_allowance(self):
        old = [self.new_id(0xE1), self.new_id(0xE2)]
        for workspace in old:
            main._workspace_db(workspace, "198.51.100.8")
        with main._accounts() as db:
            db.execute("DELETE FROM workspace_log WHERE workspace IN (?,?)", tuple(old))
        main._ready.clear()
        main._seen.clear()
        with mock.patch.object(main, "NEW_WORKSPACES_PER_IP_PER_DAY", 1):
            for workspace in old:
                main._workspace_db(workspace, "198.51.100.9")
            self.assertIsNotNone(main._workspace_db(self.new_id(0xE3), "198.51.100.9"))

    def test_the_api_answers_429_with_a_clear_message(self):
        with mock.patch.object(main, "_workspace_db", side_effect=main.TooManyNewWorkspaces()):
            status, _ = asgi_get("/api/tasks", {"x-workspace": "e" * 32})
        self.assertEqual(status, 429)

    def test_the_log_keeps_a_hash_not_the_address(self):
        main._workspace_db(self.new_id(0xD1), "198.51.100.70")
        with main._accounts() as db:
            row = db.execute("SELECT ip_key FROM workspace_log WHERE workspace=?", (self.new_id(0xD1),)).fetchone()
        self.assertNotIn("198.51.100.70", row["ip_key"])


if __name__ == "__main__":
    unittest.main()
