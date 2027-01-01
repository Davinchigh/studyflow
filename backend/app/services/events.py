"""Classes, tests, calendar import, and the dated agenda."""
from datetime import date, datetime, timezone

from fastapi import HTTPException

from .. import planner
from ..db import database


def insert_event(db, event, now_iso):
    """Insert one timetable row and return it as a dict."""
    cursor = db.execute(
        "INSERT INTO events(title,kind,subject,date,weekday,start_time,end_time,location,until,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (event["title"], event["kind"], event.get("subject") or "", event.get("date"), event.get("weekday"),
         event.get("start_time"), event.get("end_time"), event.get("location") or "", event.get("until"), now_iso),
    )
    return dict(db.execute("SELECT * FROM events WHERE id=?", (cursor.lastrowid,)).fetchone())


def _require_when(event):
    """A class needs a weekday; a test or event needs a date."""
    if event.kind == "class" and event.weekday is None:
        raise HTTPException(status_code=422, detail="A class needs a weekday")
    if event.kind != "class" and event.date is None:
        raise HTTPException(status_code=422, detail="Tests and events need a date")


def list_events():
    """Every stored class, test, and event, ordered for the schedule screen."""
    with database() as db:
        return [dict(row) for row in db.execute("SELECT * FROM events ORDER BY kind, date, weekday, start_time")]


def create_event(event):
    """Add a class, test, or event. A test gets study sessions planned before it."""
    _require_when(event)
    today, now_iso = date.today(), datetime.now(timezone.utc).isoformat()
    data = event.model_dump()
    data["date"] = (event.date or today).isoformat()
    with database() as db:
        created = insert_event(db, data, now_iso)
        planned = planner.plan_for_test(db, created, today, now_iso) if event.plan_study else []
    return {**created, "planned_sessions": planned}


def update_event(event_id: int, event):
    """Edit a class, test, or event. A moved test gets its study sessions re-planned."""
    _require_when(event)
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


def delete_event(event_id: int):
    """Remove a class, test, or event, and a test's unfinished study sessions."""
    with database() as db:
        event = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        if event is None:
            raise HTTPException(status_code=404, detail="Event not found")
        db.execute("DELETE FROM events WHERE id=?", (event_id,))
        if event["kind"] == "test":
            planner.remove_test_sessions(db, event, deleted=True)


def import_calendar(payload):
    """Import an iCalendar export. Past one-off dates and duplicates are skipped."""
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
            created = insert_event(db, item, now_iso)
            counts[item["kind"]] += 1
            counts["study_sessions"] += len(planner.plan_for_test(db, created, today, now_iso))
    return counts


def agenda(days: int = 7):
    """Dated agenda for the next N days, with weekly classes expanded."""
    days = max(1, min(days, 31))
    with database() as db:
        events = [dict(row) for row in db.execute("SELECT * FROM events")]
    return planner.occurrences(events, date.today(), days)


def add_events(payload):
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
            created = insert_event(db, data, now_iso)
            counts[event.kind] += 1
            counts["study_sessions"] += len(planner.plan_for_test(db, created, today, now_iso))
    return counts
