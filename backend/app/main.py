from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from collections import defaultdict, deque
from pathlib import Path
import hashlib
import json
import logging
import re
import sqlite3
import os
import threading
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from . import ai, auth, planner

BACKEND_DIR = Path(__file__).resolve().parents[1]
# Single-database path, used by local scripts and tests that call the functions directly.
DB_PATH = Path(os.getenv("STUDY_DB_PATH", str(BACKEND_DIR / "study_planner.db")))
# Each tester's browser gets its own workspace: a separate SQLite file named by a random id.
DATA_DIR = Path(os.getenv("STUDY_DATA_DIR", str(BACKEND_DIR / "data")))
ALLOWED_ORIGINS = [origin.strip() for origin in os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if origin.strip()]
MAX_WORKSPACES = int(os.getenv("MAX_WORKSPACES", "1000"))
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "240"))
# One visitor must not be able to fill every workspace: each network may start only so many new
# workspaces a day (enough for a classroom on one Wi-Fi), and when the cap is reached, unsaved workspaces left unopened this long are freed.
NEW_WORKSPACES_PER_IP_PER_DAY = int(os.getenv("NEW_WORKSPACES_PER_IP_PER_DAY", "40"))
WORKSPACE_IDLE_DAYS = int(os.getenv("WORKSPACE_IDLE_DAYS", "30"))
# Daily allowances for the free Gemini quota, per plan and per network, so one person can't use it up for everyone.
AI_MESSAGES_PER_DAY = int(os.getenv("AI_MESSAGES_PER_DAY", "40"))
AI_PHOTOS_PER_DAY = int(os.getenv("AI_PHOTOS_PER_DAY", "6"))
# Hosted: a Postgres URL (e.g. Neon). Each workspace is then a schema instead of a SQLite file.
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
WORKSPACE_ID = re.compile(r"^[a-f0-9]{32}$")

logger = logging.getLogger("studyflow")
app = FastAPI(title="Study Planner API", version="1.1.0")
current_db = ContextVar("current_db", default=DB_PATH)
_ready = set()
_ready_lock = threading.Lock()
_hits = defaultdict(deque)
_hits_lock = threading.Lock()


def connect(path=None, setup=False):
    """setup=True (Postgres only): leave search_path unset so the caller can lock first."""
    target = path or current_db.get()
    if DATABASE_URL:
        from .pg import Connection
        return Connection(DATABASE_URL, target, use_schema=not setup)
    db = sqlite3.connect(target)
    db.row_factory = sqlite3.Row
    return db


@contextmanager
def database(path=None, setup=False):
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
    if not DATABASE_URL:
        return ()
    from psycopg import errors
    return (errors.UniqueViolation, errors.DuplicateSchema, errors.DuplicateTable)


def initialize(path=DB_PATH, attempts=3, seed=True):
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
    if not DATABASE_URL:
        path.parent.mkdir(parents=True, exist_ok=True)
    # One transaction: the lock is held until commit, so a second request cannot see the
    # schema before its tables and seed data exist, and cannot seed it twice.
    with database(path, setup=True) as db:
        if DATABASE_URL:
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
        if DATABASE_URL:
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


if not DATABASE_URL:
    initialize()


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "unknown")


def _rate_limited(ip: str) -> bool:
    now = time.monotonic()
    with _hits_lock:
        window = _hits[ip]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= RATE_LIMIT_PER_MINUTE:
            return True
        window.append(now)
        return False


_sqlite_setup_lock = threading.Lock()


@contextmanager
def _no_lock():
    yield


class TooManyNewWorkspaces(Exception):
    """This network has started its daily allowance of new workspaces."""


def _ip_key(ip: str) -> str:
    # Stored hashed: the log only needs to tell networks apart, not keep their addresses.
    return hashlib.sha256(f"studyflow:{ip}".encode()).hexdigest()[:24]


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _workspace_exists(workspace: str) -> bool:
    if DATABASE_URL:
        from . import pg
        return pg.workspace_exists(DATABASE_URL, f"ws_{workspace}")
    return (DATA_DIR / f"ws_{workspace}.db").exists()


def _workspace_count() -> int:
    if DATABASE_URL:
        from . import pg
        return pg.count_workspaces(DATABASE_URL)
    return sum(1 for _ in DATA_DIR.glob("ws_*.db")) if DATA_DIR.exists() else 0


def _drop_workspace(workspace: str):
    if DATABASE_URL:
        from . import pg
        pg.drop_workspace(DATABASE_URL, f"ws_{workspace}")
        target = f"ws_{workspace}"
    else:
        target = DATA_DIR / f"ws_{workspace}.db"
        target.unlink(missing_ok=True)
    with _ready_lock:
        _ready.discard(target)


def _free_idle_workspaces(limit=25) -> int:
    """Delete unsaved workspaces nobody has opened for WORKSPACE_IDLE_DAYS. Returns how many."""
    cutoff = _iso(datetime.now(timezone.utc) - timedelta(days=WORKSPACE_IDLE_DAYS))
    with _accounts() as db:
        rows = db.execute("SELECT workspace FROM workspace_log WHERE last_seen < ? "
                          "AND workspace NOT IN (SELECT workspace FROM accounts) "
                          "ORDER BY last_seen LIMIT ?", (cutoff, limit)).fetchall()
    freed = 0
    for row in rows:
        workspace = row["workspace"]
        if not WORKSPACE_ID.match(workspace):
            continue
        _drop_workspace(workspace)
        with _accounts() as db:
            db.execute("DELETE FROM workspace_log WHERE workspace=?", (workspace,))
        freed += 1
    if freed:
        logger.info("Freed %s idle workspaces", freed)
    return freed


_seen = {}
SEEN_EVERY_SECONDS = 3600


def _note_use(workspace: str, ip: str, created: bool = False):
    """Record when a workspace was last opened (at most hourly per server instance)."""
    now = time.monotonic()
    if not created and now - _seen.get(workspace, -SEEN_EVERY_SECONDS) < SEEN_EVERY_SECONDS:
        return
    _seen[workspace] = now
    stamp = _iso(datetime.now(timezone.utc))
    with _accounts() as db:
        db.execute("INSERT INTO workspace_log(workspace,ip_key,created_at,last_seen) VALUES(?,?,?,?) "
                   "ON CONFLICT(workspace) DO UPDATE SET last_seen=excluded.last_seen",
                   # A plan that already existed (older than this log) counts against nobody's allowance.
                   (workspace, _ip_key(ip) if created else "", stamp, stamp))


def _check_room_for_new(ip: str) -> bool:
    """Raise if this network has started too many workspaces today; False if every workspace is taken."""
    since = _iso(datetime.now(timezone.utc) - timedelta(days=1))
    with _accounts() as db:
        started = db.execute("SELECT COUNT(*) AS n FROM workspace_log WHERE ip_key=? AND created_at > ?",
                             (_ip_key(ip), since)).fetchone()["n"]
    if started >= NEW_WORKSPACES_PER_IP_PER_DAY:
        raise TooManyNewWorkspaces()
    if _workspace_count() < MAX_WORKSPACES:
        return True
    return _free_idle_workspaces() > 0 and _workspace_count() < MAX_WORKSPACES


def _workspace_db(workspace: str, ip: str = "unknown"):
    """This workspace's database (a SQLite path, or a Postgres schema name), created and seeded on first use.

    None when every workspace is taken. Raises TooManyNewWorkspaces when this network has started its
    daily allowance of new ones.
    """
    target = f"ws_{workspace}" if DATABASE_URL else DATA_DIR / f"ws_{workspace}.db"
    with _ready_lock:
        known = target in _ready
    created = False
    if not known:
        # SQLite (local) has no cross-request lock of its own, so serialise setup here.
        # Postgres serialises it per workspace in pg.Connection.ensure_schema.
        with (_sqlite_setup_lock if not DATABASE_URL else _no_lock()):
            if not _workspace_exists(workspace):
                if not _check_room_for_new(ip):
                    return None
                created = True
            if not DATABASE_URL:
                DATA_DIR.mkdir(parents=True, exist_ok=True)
            initialize(target, seed=created)
        with _ready_lock:
            _ready.add(target)
    _note_use(workspace, ip, created)
    return target


# Accounts: which signed-in user owns which workspace. Lives beside the workspaces
# (Postgres "public" schema, or the main SQLite file locally).
ACCOUNTS_DB = "public" if DATABASE_URL else DB_PATH
OWNER_TTL_SECONDS = 30
current_user = ContextVar("current_user", default=None)
_owners = {}
_owners_lock = threading.Lock()
_accounts_ready = False


def _accounts():
    global _accounts_ready
    if not _accounts_ready:
        # Every request reaches this first, so on a fresh database several instances can create
        # the table at once; CREATE TABLE IF NOT EXISTS alone can then hit a duplicate-key error.
        with database(ACCOUNTS_DB, setup=True) as conn:
            if DATABASE_URL:
                conn.lock("studyflow:accounts")
                conn.use_schema()
            conn.execute("""CREATE TABLE IF NOT EXISTS accounts (
                user_id TEXT PRIMARY KEY,
                workspace TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            )""")
            # When each workspace was started and last opened, and from which network (hashed).
            conn.execute("""CREATE TABLE IF NOT EXISTS workspace_log (
                workspace TEXT PRIMARY KEY,
                ip_key TEXT NOT NULL,
                created_at TEXT NOT NULL,
                last_seen TEXT NOT NULL
            )""")
            # How many AI requests each plan and each network (hashed) made per day.
            conn.execute("""CREATE TABLE IF NOT EXISTS ai_usage (
                who TEXT NOT NULL,
                day TEXT NOT NULL,
                kind TEXT NOT NULL,
                uses INTEGER NOT NULL,
                PRIMARY KEY (who, day, kind)
            )""")
        _accounts_ready = True
    return database(ACCOUNTS_DB)


def _owner(workspace: str):
    """The user id that owns this workspace, or None. Cached briefly per server instance."""
    now = time.monotonic()
    with _owners_lock:
        cached = _owners.get(workspace)
        if cached and now - cached[1] < OWNER_TTL_SECONDS:
            return cached[0]
    with _accounts() as db:
        row = db.execute("SELECT user_id FROM accounts WHERE workspace=?", (workspace,)).fetchone()
    owner = row["user_id"] if row else None
    with _owners_lock:
        _owners[workspace] = (owner, now)
    return owner


@app.middleware("http")
async def workspace_scope(request: Request, call_next):
    # An unhandled error would be answered outside the CORS middleware, and the browser would
    # then report a CORS block that hides the real failure. Answer it here instead.
    try:
        return await _scoped_request(request, call_next)
    except Exception:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "StudyFlow hit a server error. Please try again."}, status_code=500)


async def _scoped_request(request: Request, call_next):
    path = request.url.path
    if request.method == "OPTIONS" or not path.startswith("/api/") or path == "/api/health":
        return await call_next(request)
    if _rate_limited(_client_ip(request)):
        return JSONResponse({"detail": "Too many requests. Wait a minute and try again."}, status_code=429)
    workspace = request.headers.get("x-workspace", "").lower()
    if not WORKSPACE_ID.match(workspace):
        return JSONResponse({"detail": "Missing or invalid workspace id."}, status_code=400)
    try:
        user = auth.user_from_header(request.headers.get("authorization", ""))
    except auth.InvalidToken as error:
        logger.warning("Rejected sign-in token: %s", error)
        return JSONResponse({"detail": "Your sign-in has expired. Please sign in again.", "code": "signed_out"}, status_code=401)
    # A plan saved to an account opens only for that account. Claiming handles its own checks.
    if path != "/api/account/claim":
        owner = _owner(workspace)
        if owner and owner != user:
            return JSONResponse({"detail": "This plan is saved to an account. Sign in to open it.", "code": "owned"}, status_code=403)
    db_path = None
    # The account routes only read and write who owns a plan, so they never start one. A new account's
    # plan is made by its first real request; signing in to an existing one makes nothing.
    if path not in ("/api/account", "/api/account/claim"):
        # A signed-in person has their own daily allowance, so a busy shared network
        # (a school, a campus) never stops them opening or saving their plan.
        try:
            db_path = _workspace_db(workspace, f"user:{user}" if user else _client_ip(request))
        except TooManyNewWorkspaces:
            return JSONResponse({"detail": "Several new plans have been started from your network today. "
                                           "Please try again tomorrow, or sign in to open a saved plan.",
                                 "code": "too_many_new"}, status_code=429)
        if db_path is None:
            return JSONResponse({"detail": "StudyFlow's test is full right now. Please try again later."}, status_code=503)
    request.state.workspace = workspace
    request.state.network = _ip_key(_client_ip(request))
    token = current_db.set(db_path)
    user_token = current_user.set(user)
    try:
        return await call_next(request)
    finally:
        current_user.reset(user_token)
        current_db.reset(token)


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}


@app.middleware("http")
async def security_headers(request: Request, call_next):
    # The API only returns JSON, so it can forbid everything a browser might otherwise load or frame.
    response = await call_next(request)
    docs_page = request.url.path in ("/docs", "/redoc")  # FastAPI's own docs pages load scripts from a CDN.
    for name, value in SECURITY_HEADERS.items():
        if not (docs_page and name == "Content-Security-Policy"):
            response.headers.setdefault(name, value)
    return response


# Added last so it wraps everything: error responses from the workspace check still carry CORS headers.
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-Workspace", "Authorization"],
)


class TaskCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=2, max_length=120)
    subject: str = Field(min_length=2, max_length=60)
    due_date: date
    estimated_minutes: int = Field(ge=5, le=600)


class FocusSessionCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    session_key: str = Field(min_length=1, max_length=80)
    task_title: str = Field(min_length=2, max_length=120)
    subject: str = Field(min_length=2, max_length=60)
    duration_minutes: int = Field(ge=1, le=45)


def task_dict(row):
    return {**dict(row), "completed": bool(row["completed"])}


@app.get("/api/account")
def account(request: Request):
    """Whether sign-in is available, and whether this plan is saved to the signed-in account."""
    workspace = request.headers.get("x-workspace", "").lower()
    user = current_user.get()
    return {"sign_in_available": auth.enabled(), "signed_in": user is not None,
            "saved": user is not None and _owner(workspace) == user}


@app.post("/api/account/claim")
def claim_workspace(request: Request):
    """Save the current plan to the signed-in account, or return the plan the account already has."""
    user = current_user.get()
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to save your plan.")
    workspace = request.headers.get("x-workspace", "").lower()
    with _accounts() as db:
        mine = db.execute("SELECT workspace FROM accounts WHERE user_id=?", (user,)).fetchone()
        if mine:
            return {"workspace": mine["workspace"], "switched": mine["workspace"] != workspace}
        taken = db.execute("SELECT user_id FROM accounts WHERE workspace=?", (workspace,)).fetchone()
        if taken:
            raise HTTPException(status_code=409, detail="This plan already belongs to another account.")
        # A simultaneous claim (a double click, or two tabs) may insert first: read what won
        # instead of failing on the unique key.
        inserted = db.execute("INSERT INTO accounts(user_id,workspace,created_at) VALUES(?,?,?) ON CONFLICT DO NOTHING",
                              (user, workspace, datetime.now(timezone.utc).isoformat())).rowcount
        if not inserted:
            mine = db.execute("SELECT workspace FROM accounts WHERE user_id=?", (user,)).fetchone()
            if mine:
                return {"workspace": mine["workspace"], "switched": mine["workspace"] != workspace}
            raise HTTPException(status_code=409, detail="This plan already belongs to another account.")
    with _owners_lock:
        _owners[workspace] = (user, time.monotonic())
    # created: this account is new, so the app can offer a fresh start and a short tour.
    # existing: this browser already had a plan, so the app must ask before clearing anything.
    return {"workspace": workspace, "switched": False, "created": True, "existing": _workspace_exists(workspace)}


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/tasks")
def list_tasks():
    with database() as db:
        # Sessions store the task title they were recorded against, so studied time joins on title.
        rows = db.execute(
            """SELECT t.*, COALESCE((SELECT SUM(s.duration_minutes) FROM focus_sessions s
                                     WHERE s.task_title = t.title AND s.subject = t.subject), 0) AS studied_minutes
               FROM study_tasks t ORDER BY t.completed, t.due_date, t.id"""
        ).fetchall()
    return [task_dict(row) for row in rows]


@app.post("/api/sessions", status_code=201)
def create_focus_session(session: FocusSessionCreate):
    completed_at = datetime.now(timezone.utc).isoformat()
    with database() as db:
        db.execute(
            "INSERT INTO focus_sessions(session_key,task_title,subject,duration_minutes,completed_at) VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING",
            (session.session_key, session.task_title, session.subject, session.duration_minutes, completed_at),
        )
        row = db.execute("SELECT * FROM focus_sessions WHERE session_key=?", (session.session_key,)).fetchone()
    return dict(row)


@app.post("/api/tasks", status_code=201)
def create_task(task: TaskCreate):
    with database() as db:
        cursor = db.execute(
            "INSERT INTO study_tasks(title,subject,due_date,estimated_minutes,created_at) VALUES(?,?,?,?,?)",
            (task.title, task.subject, task.due_date.isoformat(), task.estimated_minutes, datetime.now(timezone.utc).isoformat()),
        )
        row = db.execute("SELECT * FROM study_tasks WHERE id=?", (cursor.lastrowid,)).fetchone()
    return task_dict(row)


@app.put("/api/tasks/{task_id}")
def update_task(task_id: int, task: TaskCreate):
    with database() as db:
        cursor = db.execute(
            "UPDATE study_tasks SET title=?,subject=?,due_date=?,estimated_minutes=? WHERE id=?",
            (task.title, task.subject, task.due_date.isoformat(), task.estimated_minutes, task_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Study task not found")
        row = db.execute("SELECT * FROM study_tasks WHERE id=?", (task_id,)).fetchone()
    return task_dict(row)


@app.patch("/api/tasks/{task_id}/complete")
def toggle_task(task_id: int):
    with database() as db:
        row = db.execute("SELECT * FROM study_tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Study task not found")
        db.execute("UPDATE study_tasks SET completed=? WHERE id=?", (0 if row["completed"] else 1, task_id))
        updated = db.execute("SELECT * FROM study_tasks WHERE id=?", (task_id,)).fetchone()
    return task_dict(updated)


@app.delete("/api/tasks/{task_id}", status_code=204)
def delete_task(task_id: int):
    with database() as db:
        cursor = db.execute("DELETE FROM study_tasks WHERE id=?", (task_id,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Study task not found")


def _empty_plan(db):
    db.execute("DELETE FROM study_tasks")
    db.execute("DELETE FROM focus_sessions")
    db.execute("DELETE FROM events")
    db.execute("DELETE FROM assistant_undo")


@app.post("/api/plan/clear")
def clear_plan():
    """Remove every task, session and timetable entry so the student starts with a blank plan."""
    with database() as db:
        _empty_plan(db)
    return {"status": "cleared"}


@app.post("/api/demo/reset")
def reset_demo():
    with database() as db:
        _empty_plan(db)
        seed_demo(db)
    return {"status": "reset"}


Day = date  # the field below is named `date`, which would shadow the type inside the class


class EventCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=2, max_length=120)
    kind: str = Field(pattern="^(class|test|event)$")
    subject: str = Field(default="", max_length=60)
    date: Day | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)
    start_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    end_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    location: str = Field(default="", max_length=120)
    plan_study: bool = True


class CalendarImport(BaseModel):
    content: str = Field(min_length=10, max_length=2_000_000)


class AssistantMessage(BaseModel):
    message: str = Field(min_length=1, max_length=500)


def _insert_event(db, event, now_iso):
    cursor = db.execute(
        "INSERT INTO events(title,kind,subject,date,weekday,start_time,end_time,location,until,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (event["title"], event["kind"], event.get("subject") or "", event.get("date"), event.get("weekday"),
         event.get("start_time"), event.get("end_time"), event.get("location") or "", event.get("until"), now_iso),
    )
    return dict(db.execute("SELECT * FROM events WHERE id=?", (cursor.lastrowid,)).fetchone())


@app.get("/api/events")
def list_events():
    with database() as db:
        return [dict(row) for row in db.execute("SELECT * FROM events ORDER BY kind, date, weekday, start_time")]


@app.post("/api/events", status_code=201)
def create_event(event: EventCreate):
    if event.kind == "class" and event.weekday is None:
        raise HTTPException(status_code=422, detail="A class needs a weekday")
    if event.kind != "class" and event.date is None:
        raise HTTPException(status_code=422, detail="Tests and events need a date")
    today, now_iso = date.today(), datetime.now(timezone.utc).isoformat()
    data = event.model_dump()
    data["date"] = (event.date or today).isoformat()
    with database() as db:
        created = _insert_event(db, data, now_iso)
        planned = planner.plan_for_test(db, created, today, now_iso) if event.plan_study else []
    return {**created, "planned_sessions": planned}


@app.put("/api/events/{event_id}")
def update_event(event_id: int, event: EventCreate):
    if event.kind == "class" and event.weekday is None:
        raise HTTPException(status_code=422, detail="A class needs a weekday")
    if event.kind != "class" and event.date is None:
        raise HTTPException(status_code=422, detail="Tests and events need a date")
    today, now_iso = date.today(), datetime.now(timezone.utc).isoformat()
    with database() as db:
        before = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        if before is None:
            raise HTTPException(status_code=404, detail="Event not found")
        db.execute(
            "UPDATE events SET title=?, kind=?, subject=?, date=?, weekday=?, start_time=?, end_time=?, location=? WHERE id=?",
            (event.title, event.kind, event.subject, (event.date or date.fromisoformat(before["date"] or today.isoformat())).isoformat(),
             event.weekday if event.kind == "class" else None, event.start_time, event.end_time, event.location, event_id),
        )
        updated = dict(db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone())
        planned = []
        # A test that moved or was renamed gets its unfinished sessions re-planned around the new date.
        if before["kind"] == "test" and (before["date"] != updated["date"] or before["title"] != updated["title"] or updated["kind"] != "test"):
            planner.remove_test_sessions(db, before)
        if updated["kind"] == "test" and event.plan_study:
            planned = planner.plan_for_test(db, updated, today, now_iso)
    return {**updated, "planned_sessions": planned}


@app.delete("/api/events/{event_id}", status_code=204)
def delete_event(event_id: int):
    with database() as db:
        event = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        if event is None:
            raise HTTPException(status_code=404, detail="Event not found")
        db.execute("DELETE FROM events WHERE id=?", (event_id,))
        if event["kind"] == "test":
            planner.remove_test_sessions(db, event, deleted=True)


@app.post("/api/events/import")
def import_calendar(payload: CalendarImport):
    parsed = planner.parse_ics(payload.content)
    if not parsed:
        raise HTTPException(status_code=422, detail="No events found. Export your calendar as an .ics file and try again.")
    today, now_iso = date.today(), datetime.now(timezone.utc).isoformat()
    counts = {"class": 0, "test": 0, "event": 0, "skipped": 0, "study_sessions": 0}
    with database() as db:
        for item in parsed[:2000]:
            duplicate = db.execute(
                "SELECT 1 FROM events WHERE title=? AND kind=? AND COALESCE(date,'')=COALESCE(?,'') AND COALESCE(weekday,-1)=COALESCE(?,-1) AND COALESCE(start_time,'')=COALESCE(?,'')",
                (item["title"], item["kind"], item["date"], item["weekday"], item["start_time"]),
            ).fetchone()
            # Past one-off events add nothing to a plan; skip them along with duplicates.
            if duplicate or (item["kind"] != "class" and item["date"] < today.isoformat()):
                counts["skipped"] += 1
                continue
            created = _insert_event(db, item, now_iso)
            counts[item["kind"]] += 1
            counts["study_sessions"] += len(planner.plan_for_test(db, created, today, now_iso))
    return counts


@app.get("/api/agenda")
def agenda(days: int = 7):
    days = max(1, min(days, 31))
    with database() as db:
        events = [dict(row) for row in db.execute("SELECT * FROM events")]
    return planner.occurrences(events, date.today(), days)


def _snapshot(db):
    return json.dumps({
        "study_tasks": [dict(row) for row in db.execute("SELECT * FROM study_tasks")],
        "events": [dict(row) for row in db.execute("SELECT * FROM events")],
    })


def _restore(db, snapshot):
    data = json.loads(snapshot)
    for table in ("study_tasks", "events"):
        db.execute(f"DELETE FROM {table}")
        for row in data[table]:
            columns = ",".join(row)
            db.execute(f"INSERT INTO {table}({columns}) VALUES({','.join('?' * len(row))})", tuple(row.values()))
        if hasattr(db, "reset_ids"):
            db.reset_ids(table)
    planner.link_old_sessions(db)  # an undo saved before the link existed restores rows without it


def _take_ai_allowance(request: Request, kind: str) -> bool:
    """Count one AI request against this plan and this network. False when either is used up today."""
    limit = AI_PHOTOS_PER_DAY if kind == "photo" else AI_MESSAGES_PER_DAY
    today = date.today().isoformat()
    who = [f"ws:{request.state.workspace}", f"net:{request.state.network}"]
    with _accounts() as db:
        for key in who:
            row = db.execute("SELECT uses FROM ai_usage WHERE who=? AND day=? AND kind=?", (key, today, kind)).fetchone()
            if row and row["uses"] >= limit:
                return False
        for key in who:
            db.execute("INSERT INTO ai_usage(who,day,kind,uses) VALUES(?,?,?,1) "
                       "ON CONFLICT(who,day,kind) DO UPDATE SET uses=ai_usage.uses+1", (key, today, kind))
        # Yesterday's counts are no longer needed.
        db.execute("DELETE FROM ai_usage WHERE day < ?", ((date.today() - timedelta(days=2)).isoformat(),))
    return True


# Messages that already read as a StudyFlow command go straight to the parser: faster, and they save free AI quota.
COMMAND_START = re.compile(
    r"^\s*(help|\?|class|lecture|lab|tutorial|test|exam|quiz|midterm|event|task|todo|move|reschedule|done|"
    r"delete|remove|what'?s|whats|this week|today|tomorrow|next)\b", re.I)


def _run_commands(db, commands, today, now_iso):
    replies, changed = [], False
    for command in commands:
        result = planner.handle_message(db, command, today, now_iso)
        if result["reply"].startswith("I didn't understand"):
            continue
        replies.append(result["reply"])
        changed = changed or result["changed"]
    return replies, changed


@app.post("/api/assistant")
def assistant(payload: AssistantMessage, request: Request):
    now_iso = datetime.now(timezone.utc).isoformat()
    today = date.today()
    with database() as db:
        if re.match(r"^\s*(undo|undo that|take that back|revert)\s*[.!]?\s*$", payload.message, re.I):
            saved = db.execute("SELECT * FROM assistant_undo WHERE id=1").fetchone()
            if saved is None:
                return {"reply": "There's nothing to undo.", "changed": False, "undoable": False}
            _restore(db, saved["snapshot"])
            db.execute("DELETE FROM assistant_undo")
            return {"reply": f"Undone: {saved['label']}", "changed": True, "undoable": False}
        # Keep the plan as it was before this message, so one undo can put it back.
        before = _snapshot(db)
        result = None
        if ai.available() and not COMMAND_START.match(payload.message):
            if not _take_ai_allowance(request, "message"):
                result = planner.handle_message(db, payload.message, today, now_iso)
                if result["reply"].startswith("I didn't understand"):
                    result["reply"] = ("You've used today's free AI messages, so I can only follow short commands until tomorrow.\n"
                                       + planner.HELP)
            else:
                try:
                    subjects = [row[0] for row in db.execute(
                        "SELECT DISTINCT subject FROM study_tasks WHERE subject != '' UNION SELECT DISTINCT subject FROM events WHERE subject != ''")]
                    tasks = [f"{row['title']} ({row['subject']}, due {row['due_date']})" for row in db.execute(
                        "SELECT title, subject, due_date FROM study_tasks WHERE completed=0 ORDER BY due_date LIMIT 40")]
                    events = [f"{row['title']} ({row['kind']}{', ' + row['date'] if row['kind'] != 'class' else ''})" for row in db.execute(
                        "SELECT DISTINCT title, kind, date FROM events WHERE kind != 'class' OR weekday IS NOT NULL ORDER BY kind, date LIMIT 40")]
                    planned = ai.plan_commands(payload.message, today, subjects, tasks, events)
                    replies, changed = _run_commands(db, planned["commands"], today, now_iso)
                    words = "\n".join(([planned["reply"]] if planned["reply"] else []) + replies)
                    result = {"reply": words or "I'm not sure what to change. Could you say it another way?", "changed": changed}
                except ai.Unavailable:
                    result = None  # Fall back to the command parser below.
        if result is None:
            result = planner.handle_message(db, payload.message, today, now_iso)
        if result["changed"]:
            db.execute("DELETE FROM assistant_undo")
            db.execute("INSERT INTO assistant_undo(id,label,snapshot,created_at) VALUES(1,?,?,?)",
                       (result["reply"].split("\n")[0][:200], before, now_iso))
        return {**result, "undoable": result["changed"]}


class TimetablePhoto(BaseModel):
    # Base64 file data: a photo (shrunk by the app), a PDF up to about 3 MB, or a small text/CSV file.
    # Stays under Vercel's 4.5 MB request limit.
    image: str = Field(min_length=20, max_length=4_400_000)
    mime: str = Field(pattern=r"^(image/(jpeg|png|webp|heic|heif)|application/pdf|text/(plain|csv|html))$")


TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _clean_item(item, today):
    """Keep only well-formed classes and future tests from what the model read."""
    kind = item.get("kind")
    title = str(item.get("title") or "").strip()[:120]
    start = str(item.get("start_time") or "").strip()
    end = str(item.get("end_time") or "").strip()
    if kind not in ("class", "test") or len(title) < 2 or not TIME.match(start):
        return None
    clean = {"kind": kind, "title": title, "subject": str(item.get("subject") or "").strip()[:60] or title[:60],
             "start_time": start, "end_time": end if TIME.match(end) and end > start else None,
             "location": str(item.get("location") or "").strip()[:120], "weekday": None, "date": None}
    if kind == "class":
        weekday = item.get("weekday")
        if not isinstance(weekday, int) or not 0 <= weekday <= 6:
            return None
        clean["weekday"] = weekday
    else:
        try:
            day = date.fromisoformat(str(item.get("date") or ""))
        except ValueError:
            return None
        if day < today:
            return None
        clean["date"] = day.isoformat()
    return clean


@app.post("/api/timetable/photo")
def read_timetable_photo(payload: TimetablePhoto, request: Request):
    """Read classes and tests from a timetable photo. Nothing is saved: the app shows them for review first."""
    if not ai.available():
        raise HTTPException(status_code=503, detail="Reading timetable files isn't switched on yet. Add classes by hand or upload an .ics calendar file.")
    if not _take_ai_allowance(request, "photo"):
        raise HTTPException(status_code=429, detail=f"You've uploaded {AI_PHOTOS_PER_DAY} timetables today, the free daily limit. Try again tomorrow.")
    today = date.today()
    try:
        result = ai.read_timetable(payload.image, payload.mime, today)
    except ai.Unavailable:
        raise HTTPException(status_code=503, detail="The timetable reader is busy right now. Please try again in a minute.")
    items = [clean for clean in (_clean_item(item, today) for item in result["items"][:80] if isinstance(item, dict)) if clean]
    note = result["note"]
    if not items and not note:
        note = "I couldn't find any classes or exams in that file. If it's a photo, try a clearer, straight-on one."
    return {"items": items, "note": note}


class TimetableItems(BaseModel):
    items: list[EventCreate] = Field(min_length=1, max_length=80)


@app.post("/api/events/batch", status_code=201)
def add_events(payload: TimetableItems):
    """Add the classes and tests a student confirmed after a photo was read."""
    today, now_iso = date.today(), datetime.now(timezone.utc).isoformat()
    counts = {"class": 0, "test": 0, "event": 0, "skipped": 0, "study_sessions": 0}
    with database() as db:
        for event in payload.items:
            if (event.kind == "class" and event.weekday is None) or (event.kind != "class" and event.date is None):
                counts["skipped"] += 1
                continue
            data = event.model_dump()
            data["date"] = (event.date or today).isoformat()
            if event.kind == "class":
                data["date"] = today.isoformat()
            duplicate = db.execute(
                "SELECT 1 FROM events WHERE title=? AND kind=? AND COALESCE(weekday,-1)=COALESCE(?,-1) AND COALESCE(start_time,'')=COALESCE(?,'') "
                "AND (kind='class' OR date=?)",
                (data["title"], data["kind"], data["weekday"], data["start_time"], data["date"]),
            ).fetchone()
            if duplicate:
                counts["skipped"] += 1
                continue
            created = _insert_event(db, data, now_iso)
            counts[event.kind] += 1
            counts["study_sessions"] += len(planner.plan_for_test(db, created, today, now_iso))
    return counts


@app.get("/api/insights")
def insights():
    with database() as db:
        rows = db.execute("SELECT * FROM study_tasks").fetchall()
        sessions = db.execute("SELECT * FROM focus_sessions").fetchall()
    today = date.today()
    total = len(rows)
    completed = sum(row["completed"] for row in rows)
    overdue = sum(not row["completed"] and date.fromisoformat(row["due_date"]) < today for row in rows)
    due_soon = sum(not row["completed"] and today <= date.fromisoformat(row["due_date"]) <= today + timedelta(days=3) for row in rows)
    minutes_left = sum(row["estimated_minutes"] for row in rows if not row["completed"])
    subjects = {}
    for row in rows:
        entry = subjects.setdefault(row["subject"], {"subject": row["subject"], "total": 0, "completed": 0, "planned_minutes": 0, "studied_minutes": 0})
        entry["total"] += 1
        entry["completed"] += int(row["completed"])
        entry["planned_minutes"] += row["estimated_minutes"]
    # Studied time per subject comes only from recorded sessions, never from estimates.
    for session in sessions:
        if session["subject"] in subjects:
            subjects[session["subject"]]["studied_minutes"] += session["duration_minutes"]
    week = []
    sessions_by_day = defaultdict(list)
    for session in sessions:
        session_day = date.fromisoformat(session["completed_at"][:10])
        if today - timedelta(days=6) <= session_day <= today:
            sessions_by_day[session_day.isoformat()].append(session)
    study_time_week = []
    for offset in range(7):
        day = today + timedelta(days=offset)
        due_that_day = [row for row in rows if not row["completed"] and row["due_date"] == day.isoformat()]
        week.append({
            "date": day.isoformat(),
            "day": day.strftime("%a"),
            "day_number": day.day,
            "tasks": len(due_that_day),
            "estimated_minutes": sum(row["estimated_minutes"] for row in due_that_day),
        })
    # Recorded focus time looks back over the last seven days, ending today.
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        day_sessions = sessions_by_day[day.isoformat()]
        study_time_week.append({
            "date": day.isoformat(),
            "day": day.strftime("%a"),
            "day_number": day.day,
            "sessions": len(day_sessions),
            "minutes": sum(session["duration_minutes"] for session in day_sessions),
        })
    return {
        "completion_rate": round(completed / total * 100) if total else 0,
        "completed_tasks": completed,
        "total_tasks": total,
        "due_soon": due_soon,
        "overdue": overdue,
        "estimated_minutes_left": minutes_left,
        "subjects": sorted(subjects.values(), key=lambda item: item["subject"]),
        "week": week,
        "study_time_week": study_time_week,
        "focus_minutes_week": sum(item["minutes"] for item in study_time_week),
        "focus_sessions_week": sum(item["sessions"] for item in study_time_week),
        "focus_minutes_total": sum(session["duration_minutes"] for session in sessions),
    }
