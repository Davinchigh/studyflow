"""Clear a plan or replace it with the sample week."""
from ..db import database, seed_demo


def empty_plan(db):
    """Remove every task, session, timetable entry, and undo snapshot."""
    db.execute("DELETE FROM study_tasks")
    db.execute("DELETE FROM focus_sessions")
    db.execute("DELETE FROM events")
    db.execute("DELETE FROM assistant_undo")


def clear_plan():
    """Leave the student with a blank plan."""
    with database() as db:
        empty_plan(db)
    return {"status": "cleared"}


def reset_demo():
    """Replace the current plan with a fresh sample week dated relative to today."""
    with database() as db:
        empty_plan(db)
        seed_demo(db)
    return {"status": "reset"}
