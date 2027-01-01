"""Database connections, workspace schema, and the sample week.

Routes and services open a connection through `database()`. They do not care
whether the workspace is a SQLite file or a Postgres schema.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
import logging
import sqlite3
import time

from . import config, planner

logger = logging.getLogger("studyflow")
current_db = ContextVar("current_db", default=config.DB_PATH)


def connect(path=None, setup=False):
    """Open this workspace's database.

    setup=True (Postgres only): leave search_path unset so the caller can lock first.
    """
    target = path or current_db.get()
    if config.DATABASE_URL:
        from .pg import Connection
        return Connection(config.DATABASE_URL, target, use_schema=not setup)
    db = sqlite3.connect(target)
    db.row_factory = sqlite3.Row
    return db


@contextmanager
def database(path=None, setup=False):
    """Yield a connection, commit on success, and roll back on error."""
    db = connect(path, setup)
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _setup_conflicts():
    """Errors meaning another request created the same Postgres objects at the same moment."""
    if not config.DATABASE_URL:
        return ()
    from psycopg import errors
    return (errors.UniqueViolation, errors.DuplicateSchema, errors.DuplicateTable)


def initialize(path=config.DB_PATH, attempts=3, seed=True):
    """Create and seed a workspace on first use, safe against simultaneous first requests.

    A new visitor's first page load sends several requests at once. pg.Connection.ensure_schema
    serialises them (see its docstring for why the lock comes first). The retry is a backstop:
    a new transaction sees what another request committed. It is logged as a warning, so if it
    ever fires in production the locking has a gap worth investigating.
    """
    conflicts = _setup_conflicts()
    for attempt in range(1, attempts + 1):
        try:
            return _create_workspace(path, seed)
        except conflicts:
            if attempt == attempts:
                raise
            logger.warning("Workspace setup collided with another request; retrying (%s)", attempt, exc_info=True)
            time.sleep(0.1 * attempt)


def _create_workspace(path, seed=True):
    """Create tables for one workspace and seed a sample week only when the plan is new."""
    if not config.DATABASE_URL:
        path.parent.mkdir(parents=True, exist_ok=True)
    # One transaction: the lock is held until commit, so a second request cannot see the
    # schema before its tables and seed data exist, and cannot seed it twice.
    with database(path, setup=True) as db:
        if config.DATABASE_URL:
            db.ensure_schema()
        db.execute("""CREATE TABLE IF NOT EXISTS study_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            subject TEXT NOT NULL,
            due_date TEXT NOT NULL,
            estimated_minutes INTEGER NOT NULL,
            completed INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            event_id INTEGER
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS focus_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_key TEXT NOT NULL UNIQUE,
            task_title TEXT NOT NULL,
            subject TEXT NOT NULL,
            duration_minutes INTEGER NOT NULL,
            completed_at TEXT NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            kind TEXT NOT NULL,
            subject TEXT NOT NULL DEFAULT '',
            date TEXT,
            weekday INTEGER,
            start_time TEXT,
            end_time TEXT,
            location TEXT NOT NULL DEFAULT '',
            until TEXT,
            created_at TEXT NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS assistant_undo (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            label TEXT NOT NULL,
            snapshot TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""")
        # Plans saved before study sessions carried their test's id. Never probe with try/except:
        # on Postgres a failed statement aborts the whole transaction.
        # Look first: ALTER TABLE locks the table even when there is nothing to add.
        if config.DATABASE_URL:
            linked = db.execute("SELECT 1 FROM information_schema.columns WHERE table_schema=current_schema() "
                                "AND table_name='study_tasks' AND column_name='event_id'").fetchone()
        else:
            linked = "event_id" in [row[1] for row in db.execute("PRAGMA table_info(study_tasks)")]
        if not linked:
            db.execute("ALTER TABLE study_tasks ADD COLUMN event_id INTEGER")
        planner.link_old_sessions(db)
        # Only a brand-new plan gets the sample week. An existing plan someone emptied stays empty.
        if seed and db.execute("SELECT COUNT(*) FROM study_tasks").fetchone()[0] == 0:
            seed_demo(db)


def seed_demo(db):
    """Load a realistic sample week, dated relative to today, so the demo never looks stale."""
    today = date.today()
    now = datetime.now(timezone.utc)
    # (title, subject, due in days, estimated minutes, completed)
    samples = [
        ("Summarise lecture notes", "Statistics", -2, 30, 1),
        ("Normalise the library schema", "Database Systems", -1, 40, 1),
        ("Finish probability problem set", "Statistics", -1, 50, 0),
        ("Review probability distributions", "Statistics", 0, 45, 0),
        ("Read chapter 4: REST design", "Computer Science", 0, 30, 1),
        ("Build a REST API revision sheet", "Computer Science", 1, 60, 0),
        ("Complete SQL practice set", "Database Systems", 2, 35, 0),
        ("Draft algorithms lab report", "Computer Science", 4, 90, 0),
        ("Flashcards: hypothesis testing", "Statistics", 5, 25, 0),
        ("Index tuning exercise", "Database Systems", 6, 45, 0),
    ]
    db.executemany(
        "INSERT INTO study_tasks(title,subject,due_date,estimated_minutes,completed,created_at) VALUES(?,?,?,?,?,?)",
        [(title, subject, (today + timedelta(days=due)).isoformat(), minutes, done, now.isoformat())
         for title, subject, due, minutes, done in samples],
    )
    # (days ago, task title, subject, minutes)
    sessions = [
        (6, "Summarise lecture notes", "Statistics", 25),
        (5, "Normalise the library schema", "Database Systems", 45),
        (5, "Normalise the library schema", "Database Systems", 20),
        (4, "Read chapter 4: REST design", "Computer Science", 30),
        (3, "Finish probability problem set", "Statistics", 45),
        (2, "Finish probability problem set", "Statistics", 25),
        (2, "Complete SQL practice set", "Database Systems", 15),
        (1, "Read chapter 4: REST design", "Computer Science", 40),
        (0, "Review probability distributions", "Statistics", 25),
    ]
    db.executemany(
        "INSERT INTO focus_sessions(session_key,task_title,subject,duration_minutes,completed_at) VALUES(?,?,?,?,?)",
        [(f"demo-{index}", title, subject, minutes, (now - timedelta(days=ago)).isoformat())
         for index, (ago, title, subject, minutes) in enumerate(sessions)],
    )
    # A sample timetable: weekly classes, one test and one academic-calendar date.
    term_start = (today - timedelta(days=today.weekday())).isoformat()
    timetable = [
        ("Statistics lecture", "class", "Statistics", term_start, 0, "09:00", "11:00", "Room B2"),
        ("Statistics lecture", "class", "Statistics", term_start, 2, "09:00", "11:00", "Room B2"),
        ("Database Systems lab", "class", "Database Systems", term_start, 1, "13:00", "15:00", "Lab 3"),
        ("Database Systems lab", "class", "Database Systems", term_start, 3, "13:00", "15:00", "Lab 3"),
        ("Computer Science seminar", "class", "Computer Science", term_start, 4, "10:00", "12:00", "Hall A"),
        ("Statistics test", "test", "Statistics", (today + timedelta(days=5)).isoformat(), None, "14:00", "15:30", "Room B2"),
        ("Mid-semester break begins", "event", "", (today + timedelta(days=9)).isoformat(), None, None, None, ""),
    ]
    db.executemany(
        "INSERT INTO events(title,kind,subject,date,weekday,start_time,end_time,location,until,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        [(*row, None, now.isoformat()) for row in timetable],
    )
    test = db.execute("SELECT * FROM events WHERE kind='test' ORDER BY id DESC LIMIT 1").fetchone()
    planner.plan_for_test(db, test, today, now.isoformat())


if not config.DATABASE_URL:
    initialize()
