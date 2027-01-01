"""Create, list, update, complete, and delete study tasks."""
from datetime import datetime, timezone

from fastapi import HTTPException

from ..db import database


def task_dict(row):
    """A task row as JSON, with completed as a true boolean."""
    return {**dict(row), "completed": bool(row["completed"])}


def list_tasks():
    """Every task, with studied minutes joined from focus sessions of the same title and subject."""
    with database() as db:
        # Sessions store the task title they were recorded against, so studied time joins on title.
        rows = db.execute(
            """SELECT t.*, COALESCE((SELECT SUM(s.duration_minutes) FROM focus_sessions s
                                     WHERE s.task_title = t.title AND s.subject = t.subject), 0) AS studied_minutes
               FROM study_tasks t ORDER BY t.completed, t.due_date, t.id"""
        ).fetchall()
    return [task_dict(row) for row in rows]


def create_task(task):
    """Insert a task and return the stored row."""
    with database() as db:
        cursor = db.execute(
            "INSERT INTO study_tasks(title,subject,due_date,estimated_minutes,created_at) VALUES(?,?,?,?,?)",
            (task.title, task.subject, task.due_date.isoformat(), task.estimated_minutes, datetime.now(timezone.utc).isoformat()),
        )
        row = db.execute("SELECT * FROM study_tasks WHERE id=?", (cursor.lastrowid,)).fetchone()
    return task_dict(row)


def update_task(task_id: int, task):
    """Replace a task's details. Raises 404 when the id is unknown."""
    with database() as db:
        cursor = db.execute(
            "UPDATE study_tasks SET title=?,subject=?,due_date=?,estimated_minutes=? WHERE id=?",
            (task.title, task.subject, task.due_date.isoformat(), task.estimated_minutes, task_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Study task not found")
        row = db.execute("SELECT * FROM study_tasks WHERE id=?", (task_id,)).fetchone()
    return task_dict(row)


def toggle_task(task_id: int):
    """Flip a task between done and open. Raises 404 when the id is unknown."""
    with database() as db:
        row = db.execute("SELECT * FROM study_tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Study task not found")
        db.execute("UPDATE study_tasks SET completed=? WHERE id=?", (0 if row["completed"] else 1, task_id))
        updated = db.execute("SELECT * FROM study_tasks WHERE id=?", (task_id,)).fetchone()
    return task_dict(updated)


def delete_task(task_id: int):
    """Remove a task. Raises 404 when the id is unknown."""
    with database() as db:
        cursor = db.execute("DELETE FROM study_tasks WHERE id=?", (task_id,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Study task not found")
