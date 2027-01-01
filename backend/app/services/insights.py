"""Workload and focus summaries. Estimated minutes and recorded study time stay separate."""
from collections import defaultdict
from datetime import date, timedelta

from ..db import database


def build_insights(rows, sessions, today: date):
    """Turn task and session rows into the Progress and Week figures.

    Studied time comes only from recorded sessions, never from estimates.
    """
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


def insights():
    """Load this workspace's tasks and sessions, then build the summary for today."""
    with database() as db:
        rows = db.execute("SELECT * FROM study_tasks").fetchall()
        sessions = db.execute("SELECT * FROM focus_sessions").fetchall()
    return build_insights(rows, sessions, date.today())
