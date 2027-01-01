"""Concurrent workspace setup against a real Postgres.

Skipped unless DATABASE_URL is set. CI starts a throwaway Postgres for these. The tests create and
drop their own ws_<random> schemas; do not point them at a database you care about.

Run from backend/:  DATABASE_URL=postgresql://user:pass@localhost:5432/db python -m unittest discover -s tests
A direct connection like this is not the same as Neon's transaction pooler, which sits in between.
"""
import contextlib
import os
import queue
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

# test_workspace_setup.py blanks DATABASE_URL so the app imports in SQLite mode; it stashes the
# original first. Read whichever is set, then import the app the same way and patch it per test.
PG_URL = (os.environ.get("STUDYFLOW_TEST_DATABASE_URL") or os.environ.get("DATABASE_URL", "")).strip()
os.environ["STUDYFLOW_TEST_DATABASE_URL"] = PG_URL
REQUIRE_PG = os.environ.get("STUDYFLOW_REQUIRE_POSTGRES") == "1"
_tmp = tempfile.TemporaryDirectory()
os.environ["STUDY_DB_PATH"] = str(Path(_tmp.name) / "main.db")
os.environ["STUDY_DATA_DIR"] = str(Path(_tmp.name) / "data")
os.environ["DATABASE_URL"] = ""

import psycopg  # noqa: E402

from app import config, db, workspaces  # noqa: E402

THREADS = 8
TABLES = ("study_tasks", "focus_sessions", "events")


def lock_waiters(admin, key):
    """How many sessions are waiting for pg_advisory_xact_lock(hashtext(key))."""
    value = admin.execute("SELECT pg_catalog.hashtext(%s)::bigint", (key,)).fetchone()[0]
    value &= 0xFFFFFFFFFFFFFFFF  # a bigint advisory key is stored as two unsigned 32-bit halves
    return admin.execute(
        "SELECT count(*) FROM pg_catalog.pg_locks WHERE locktype = 'advisory' AND NOT granted "
        "AND classid::bigint = %s AND objid::bigint = %s AND objsubid = 1",
        (value >> 32, value & 0xFFFFFFFF)).fetchone()[0]


def wait_for_waiters(admin, key, count, timeout=30):
    deadline = time.monotonic() + timeout
    while (waiting := lock_waiters(admin, key)) < count:
        if time.monotonic() > deadline:
            raise AssertionError(f"only {waiting} of {count} sessions reached the lock")
        time.sleep(0.02)


@unittest.skipUnless(PG_URL or REQUIRE_PG, "DATABASE_URL is not set, so the Postgres tests are skipped")
class PostgresSetupTests(unittest.TestCase):
    def setUp(self):
        if not PG_URL:
            self.fail("STUDYFLOW_REQUIRE_POSTGRES=1 but DATABASE_URL is not set")
        self.admin = psycopg.connect(PG_URL, autocommit=True, connect_timeout=10)
        self.addCleanup(self.admin.close)
        patch = mock.patch.object(config, "DATABASE_URL", PG_URL)
        patch.start()
        self.addCleanup(patch.stop)

    def new_schema(self):
        name = f"ws_{uuid.uuid4().hex}"
        self.addCleanup(self.admin.execute, f'DROP SCHEMA IF EXISTS "{name}" CASCADE')
        return name

    def hold_lock(self, key):
        """Take the setup lock first, so every thread is provably queued before any proceeds."""
        holder = psycopg.connect(PG_URL, connect_timeout=10)
        self.addCleanup(holder.close)
        holder.execute("SELECT pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtext(%s))", (key,))
        return holder

    def rows(self, schema):
        return {table: self.admin.execute(f'SELECT count(*) FROM "{schema}".{table}').fetchone()[0]
                for table in TABLES}

    def warm(self, conn):
        """Run some DDL on a connection so its server backend has warm caches.

        Behind Neon's pooler, requests reuse long-lived server backends. A brand-new backend
        loads caches on its first DDL statement, which also refreshes stale lookups, so a cold
        connection can hide the race.
        """
        scratch = f"ws_{uuid.uuid4().hex}"
        conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{scratch}"')
        conn.execute(f'DROP SCHEMA "{scratch}"')
        conn.commit()
        return conn

    def warm_pool(self):
        """Patch app.pg._open to hand out reused, pre-warmed connections, like a pooler."""
        from app import pg
        idle = queue.Queue()
        for _ in range(THREADS):
            conn = psycopg.connect(PG_URL, connect_timeout=10, prepare_threshold=None,
                                   cursor_factory=psycopg.ClientCursor, row_factory=pg._row_factory)
            self.addCleanup(conn.close)
            idle.put(self.warm(conn))

        class Pooled:
            def __init__(self, conn):
                self._conn = conn

            def __getattr__(self, name):
                return getattr(self._conn, name)

            def close(self):  # return to the pool instead of disconnecting
                self._conn.rollback()
                idle.put(self._conn)

        return mock.patch.object(pg, "_open", lambda url, **options: Pooled(idle.get(timeout=30)))

    def test_a_plan_saved_before_sessions_were_linked_gains_the_link(self):
        schema = self.new_schema()
        db.initialize(schema)
        self.admin.execute(f'ALTER TABLE "{schema}".study_tasks DROP COLUMN event_id')
        before = self.rows(schema)
        for _ in range(2):  # a second start changes nothing
            db.initialize(schema)
        self.assertEqual(self.rows(schema), before)
        linked = self.admin.execute(f'SELECT count(*) FROM "{schema}".study_tasks t JOIN "{schema}".events e '
                                    "ON e.id = t.event_id AND e.kind = 'test'").fetchone()[0]
        self.assertEqual(linked, 3)

    def test_simultaneous_first_requests_create_and_seed_one_workspace(self):
        self.first_requests(pooled=False)

    def test_simultaneous_first_requests_on_reused_connections(self):
        self.first_requests(pooled=True)

    def first_requests(self, pooled):
        reference = self.new_schema()
        db.initialize(reference)
        expected = self.rows(reference)
        pool = self.warm_pool() if pooled else contextlib.nullcontext()

        schema = self.new_schema()
        holder = self.hold_lock(schema)
        errors, attempts = [], []
        create = db._create_workspace

        def counted(path, seed=True):
            attempts.append(path)
            return create(path, seed)

        def first_request():
            try:
                db.initialize(schema)
            except Exception as error:  # noqa: BLE001 - every failure is a test failure
                errors.append(error)

        with pool, mock.patch.object(db, "_create_workspace", counted):
            threads = [threading.Thread(target=first_request, daemon=True) for _ in range(THREADS)]
            for thread in threads:
                thread.start()
            try:
                wait_for_waiters(self.admin, schema, THREADS)
            finally:
                holder.rollback()
            for thread in threads:
                thread.join(60)

        self.assertFalse(any(thread.is_alive() for thread in threads), "a setup request hung")
        self.assertEqual(errors, [])
        # The retry in initialize() would hide a broken lock, so it must not have been needed.
        self.assertEqual(len(attempts), THREADS, "setup only succeeded after retrying")
        count = self.admin.execute("SELECT count(*) FROM pg_catalog.pg_namespace WHERE nspname = %s",
                                   (schema,)).fetchone()[0]
        self.assertEqual(count, 1)
        self.assertEqual(self.rows(schema), expected, "the workspace was not seeded exactly once")

    def test_new_workspace_limit_and_idle_cleanup(self):
        first, second, third = (uuid.uuid4().hex for _ in range(3))
        for workspace in (first, second, third):
            self.addCleanup(self.admin.execute, f'DROP SCHEMA IF EXISTS "ws_{workspace}" CASCADE')
        network = f"net-{first}"
        with mock.patch.object(workspaces, "_accounts_ready", False), mock.patch.object(config, "NEW_WORKSPACES_PER_IP_PER_DAY", 2):
            self.assertEqual(workspaces._workspace_db(first, network), f"ws_{first}")
            workspaces._workspace_db(second, network)
            with self.assertRaises(workspaces.TooManyNewWorkspaces):
                workspaces._workspace_db(third, network)
            old = workspaces._iso(__import__('datetime').datetime.now(__import__('datetime').timezone.utc) - __import__('datetime').timedelta(days=60))
            with workspaces._accounts() as db:
                db.execute("UPDATE workspace_log SET last_seen=?, created_at=? WHERE workspace=?", (old, old, first))
            with mock.patch.object(config, "MAX_WORKSPACES", workspaces._workspace_count()):
                self.assertEqual(workspaces._workspace_db(third, f"other-{first}"), f"ws_{third}")
            self.assertFalse(workspaces._workspace_exists(first))
            self.assertTrue(workspaces._workspace_exists(second))

    def probe(self, set_search_path_first, warm=True):
        """The original statement order, in raw psycopg: does a lock wait leave a stale lookup?"""
        schema = self.new_schema()
        holder = self.hold_lock(schema)
        outcome = []

        def late_request():
            with psycopg.connect(PG_URL, cursor_factory=psycopg.ClientCursor, connect_timeout=10) as conn:
                if warm:
                    self.warm(conn)
                try:
                    if set_search_path_first:
                        conn.execute(f'SET LOCAL search_path TO "{schema}"')
                    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (schema,))
                    conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
                    conn.commit()
                    outcome.append("ok")
                except psycopg.Error as error:
                    conn.rollback()
                    outcome.append(type(error).__name__)

        thread = threading.Thread(target=late_request, daemon=True)
        thread.start()
        try:
            wait_for_waiters(self.admin, schema, 1)
            holder.execute(f'CREATE SCHEMA "{schema}"')
        finally:
            holder.commit()
        thread.join(30)
        return outcome[0] if outcome else "hung"

    @unittest.skipUnless(os.getenv("STUDYFLOW_PROBE"), "diagnostic: set STUDYFLOW_PROBE=1 to test the suspected cause")
    def test_why_the_original_lock_did_not_help(self):
        # Diagnostic for the production error. If the first assertion fails, the stale-lookup
        # explanation is wrong on this Postgres version (the fix may still hold: see the tests above).
        # The cold-connection outcome is only reported: a fresh backend may refresh its caches.
        cold = self.probe(set_search_path_first=True, warm=False)
        print(f"\n[probe] original order on a brand-new connection: {cold}")
        self.assertEqual(self.probe(set_search_path_first=True), "UniqueViolation",
                         "setting search_path before the lock did not reproduce the duplicate-schema error "
                         f"on a warm connection (cold connection gave: {cold})")
        self.assertEqual(self.probe(set_search_path_first=False), "ok",
                         "the same lock without search_path set first should let IF NOT EXISTS see the schema")


if __name__ == "__main__":
    unittest.main()
