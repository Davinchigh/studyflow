"""Record completed focus sessions. A repeated session key is stored once."""
from datetime import datetime, timezone

from ..db import database


def create_focus_session(session):
    """Insert a completed block, or return the existing row when the key was already saved."""
    completed_at = datetime.now(timezone.utc).isoformat()
    with database() as db:
        db.execute(
            "INSERT INTO focus_sessions(session_key,task_title,subject,duration_minutes,completed_at) VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING",
            (session.session_key, session.task_title, session.subject, session.duration_minutes, completed_at),
        )
        row = db.execute("SELECT * FROM focus_sessions WHERE session_key=?", (session.session_key,)).fetchone()
    return dict(row)
