"""A thin Postgres adapter so the same SQL works on SQLite (local) and Postgres (hosted).

Each workspace lives in its own Postgres schema (ws_<id>), the hosted equivalent of one
SQLite file per workspace. The adapter makes a psycopg connection behave like sqlite3:
`?` placeholders, rows readable by name or position, and `cursor.lastrowid` after INSERT.
"""
import re

import psycopg

_INSERT = re.compile(r"^\s*INSERT\s+INTO\s+(\w+)", re.I)
# Tables whose primary key is generated, so an INSERT can return the new id.
_SERIAL_TABLES = {"study_tasks", "focus_sessions", "events"}


class Row(dict):
    """A dict row that can also be read by position, like sqlite3.Row."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def _row_factory(cursor):
    """Build sqlite-like rows from a Postgres cursor description."""
    names = [column.name for column in cursor.description or []]
    return lambda values: Row(zip(names, values))


def _open(url, **options):
    """Connect, retrying once: a scaled-to-zero Neon compute can take a moment to wake."""
    try:
        return psycopg.connect(url, connect_timeout=10, prepare_threshold=None, **options)
    except psycopg.OperationalError:
        return psycopg.connect(url, connect_timeout=15, prepare_threshold=None, **options)


def _translate(sql):
    """Rewrite SQLite SQL so Postgres can run the same statement."""
    sql = sql.replace("%", "%%").replace("?", "%s")
    return sql.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")


class Cursor:
    """A thin wrapper so callers can read lastrowid after INSERT, as they do on SQLite."""

    def __init__(self, cursor, lastrowid=None):
        self._cursor = cursor
        self.lastrowid = lastrowid
        self.rowcount = cursor.rowcount

    def fetchone(self):
        return self._cursor.fetchone() if self._cursor.description else None

    def fetchall(self):
        return self._cursor.fetchall() if self._cursor.description else []

    def __iter__(self):
        return iter(self.fetchall())


class Connection:
    """A Postgres connection that accepts the same execute() calls as sqlite3."""

    def __init__(self, url, schema, use_schema=True):
        # Client-side binding: works through Neon's pooler and lets Postgres type NULL parameters.
        self._db = _open(url, cursor_factory=psycopg.ClientCursor, row_factory=_row_factory)
        self.schema = schema
        if use_schema:
            self.use_schema()

    def use_schema(self):
        """Point this transaction at the workspace schema."""
        # SET LOCAL lasts for this transaction only, so a pooled server connection never
        # carries one workspace's search_path into another request.
        self._db.execute(f'SET LOCAL search_path TO "{self.schema}"')

    def ensure_schema(self):
        """Create this workspace's schema if it is missing, then switch to it.

        Several first requests for a new workspace can arrive at once. The order matters:
        the lock must come before anything names the schema. The likely cause of the production
        duplicate-schema error (checked by tests/test_postgres_setup.py, not yet seen on Neon):
        with search_path already set to a schema that does not exist yet, Postgres resolves
        the path while parsing the lock statement and caches "no such schema" for this backend.
        Waiting for an advisory lock does not refresh that cache, so after the winner commits,
        CREATE SCHEMA IF NOT EXISTS trusts the stale answer and fails on pg_namespace's
        unique index.

        So: take the lock with the default search_path, check pg_namespace with an ordinary
        query (which reads a fresh snapshot, not the cache), create only if absent, and set
        search_path last. Connect with use_schema=False to use this.
        """
        self.lock(self.schema)
        exists = self._db.execute("SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = %s",
                                  (self.schema,)).fetchone()
        if not exists:
            self._db.execute(f'CREATE SCHEMA IF NOT EXISTS "{self.schema}"')
        self.use_schema()

    def execute(self, sql, params=()):
        """Run one statement. INSERT into a serial table also fills lastrowid."""
        match = _INSERT.match(sql)
        if match and match.group(1).lower() in _SERIAL_TABLES and "RETURNING" not in sql.upper():
            cursor = self._db.execute(_translate(sql) + " RETURNING id", params)
            row = cursor.fetchone()
            return Cursor(cursor, row["id"] if row else None)
        return Cursor(self._db.execute(_translate(sql), params))

    def executemany(self, sql, rows):
        """Run one statement for each row, matching sqlite3.executemany."""
        with self._db.cursor() as cursor:
            cursor.executemany(_translate(sql), rows)

    def reset_ids(self, table):
        """After inserting explicit ids (undo), move the id sequence past them."""
        self._db.execute(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                         f"COALESCE((SELECT MAX(id) FROM {table}), 0) + 1, false)")

    def lock(self, key):
        """Serialise first-time setup across concurrent requests, until this transaction ends."""
        self._db.execute("SELECT pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtext(%s))", (key,))

    def commit(self):
        """Commit the current transaction."""
        self._db.commit()

    def rollback(self):
        """Roll back the current transaction."""
        self._db.rollback()

    def close(self):
        """Close the underlying Postgres connection."""
        self._db.close()


def count_workspaces(url):
    """How many workspace schemas exist in this database."""
    with _open(url) as db:
        return db.execute("SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name LIKE 'ws\\_%%'").fetchone()[0]


def workspace_exists(url, schema):
    """True when this workspace schema is already present."""
    with _open(url) as db:
        return db.execute("SELECT 1 FROM information_schema.schemata WHERE schema_name = %s", (schema,)).fetchone() is not None


def drop_workspace(url, schema):
    """Delete one workspace's schema and everything in it."""
    if not re.fullmatch(r"ws_[a-f0-9]{32}", schema):
        raise ValueError("not a workspace schema")
    with _open(url) as db:
        db.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
