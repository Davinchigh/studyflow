"""Workspace lifetime, saved-plan ownership, and daily AI allowances.

A workspace is one student's plan. This module decides when a new one may be
created, who owns a saved plan, and how many Gemini calls a plan may make.
Study-planning rules do not live here.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
import hashlib
import logging
import threading
import time

from . import config
from .db import database, initialize

logger = logging.getLogger("studyflow")
_ready = set()
_ready_lock = threading.Lock()
_sqlite_setup_lock = threading.Lock()
_seen = {}
SEEN_EVERY_SECONDS = 3600
OWNER_TTL_SECONDS = 30
current_user = ContextVar("current_user", default=None)
_owners = {}
_owners_lock = threading.Lock()
_accounts_ready = False


class TooManyNewWorkspaces(Exception):
    """This network has started its daily allowance of new workspaces."""


@contextmanager
def _no_lock():
    """Postgres serialises setup itself, so SQLite's process lock is skipped."""
    yield


def accounts_target():
    """Where account rows live: Postgres public schema, or the main SQLite file."""
    return "public" if config.DATABASE_URL else config.DB_PATH


def _ip_key(ip: str) -> str:
    """Hash a network address. The log only needs to tell networks apart."""
    return hashlib.sha256(f"studyflow:{ip}".encode()).hexdigest()[:24]


def _iso(moment: datetime) -> str:
    """UTC timestamp without microseconds, matching the rest of the stored dates."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _workspace_exists(workspace: str) -> bool:
    """True when this workspace already has a SQLite file or a Postgres schema."""
    if config.DATABASE_URL:
        from . import pg
        return pg.workspace_exists(config.DATABASE_URL, f"ws_{workspace}")
    return (config.DATA_DIR / f"ws_{workspace}.db").exists()


def _workspace_count() -> int:
    """How many workspaces currently exist."""
    if config.DATABASE_URL:
        from . import pg
        return pg.count_workspaces(config.DATABASE_URL)
    return sum(1 for _ in config.DATA_DIR.glob("ws_*.db")) if config.DATA_DIR.exists() else 0


def _drop_workspace(workspace: str):
    """Delete one unsaved workspace and forget that this process already opened it."""
    if config.DATABASE_URL:
        from . import pg
        pg.drop_workspace(config.DATABASE_URL, f"ws_{workspace}")
        target = f"ws_{workspace}"
    else:
        target = config.DATA_DIR / f"ws_{workspace}.db"
        target.unlink(missing_ok=True)
    with _ready_lock:
        _ready.discard(target)


def _free_idle_workspaces(limit=25) -> int:
    """Delete unsaved workspaces nobody has opened for WORKSPACE_IDLE_DAYS. Returns how many."""
    cutoff = _iso(datetime.now(timezone.utc) - timedelta(days=config.WORKSPACE_IDLE_DAYS))
    with _accounts() as db:
        rows = db.execute("SELECT workspace FROM workspace_log WHERE last_seen < ? "
                          "AND workspace NOT IN (SELECT workspace FROM accounts) "
                          "ORDER BY last_seen LIMIT ?", (cutoff, limit)).fetchall()
    freed = 0
    for row in rows:
        workspace = row["workspace"]
        if not config.WORKSPACE_ID.match(workspace):
            continue
        _drop_workspace(workspace)
        with _accounts() as db:
            db.execute("DELETE FROM workspace_log WHERE workspace=?", (workspace,))
        freed += 1
    if freed:
        logger.info("Freed %s idle workspaces", freed)
    return freed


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
    if started >= config.NEW_WORKSPACES_PER_IP_PER_DAY:
        raise TooManyNewWorkspaces()
    if _workspace_count() < config.MAX_WORKSPACES:
        return True
    return _free_idle_workspaces() > 0 and _workspace_count() < config.MAX_WORKSPACES


def _workspace_db(workspace: str, ip: str = "unknown"):
    """This workspace's database (a SQLite path, or a Postgres schema name), created and seeded on first use.

    None when every workspace is taken. Raises TooManyNewWorkspaces when this network has started its
    daily allowance of new ones.
    """
    target = f"ws_{workspace}" if config.DATABASE_URL else config.DATA_DIR / f"ws_{workspace}.db"
    with _ready_lock:
        known = target in _ready
    created = False
    if not known:
        # SQLite (local) has no cross-request lock of its own, so serialise setup here.
        # Postgres serialises it per workspace in pg.Connection.ensure_schema.
        with (_sqlite_setup_lock if not config.DATABASE_URL else _no_lock()):
            if not _workspace_exists(workspace):
                if not _check_room_for_new(ip):
                    return None
                created = True
            if not config.DATABASE_URL:
                config.DATA_DIR.mkdir(parents=True, exist_ok=True)
            initialize(target, seed=created)
        with _ready_lock:
            _ready.add(target)
    _note_use(workspace, ip, created)
    return target


def _accounts():
    """Open the accounts store, creating its tables on first use."""
    global _accounts_ready
    if not _accounts_ready:
        # Every request reaches this first, so on a fresh database several instances can create
        # the table at once; CREATE TABLE IF NOT EXISTS alone can then hit a duplicate-key error.
        with database(accounts_target(), setup=True) as conn:
            if config.DATABASE_URL:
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
    return database(accounts_target())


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


def remember_owner(workspace: str, user: str):
    """Cache a newly claimed plan so the next request does not wait on the accounts table."""
    with _owners_lock:
        _owners[workspace] = (user, time.monotonic())


def take_ai_allowance(request, kind: str) -> bool:
    """Count one AI request against this plan and this network. False when either is used up today."""
    limit = config.AI_PHOTOS_PER_DAY if kind == "photo" else config.AI_MESSAGES_PER_DAY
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
