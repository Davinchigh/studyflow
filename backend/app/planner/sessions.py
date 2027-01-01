"""Study sessions that StudyFlow plans on the days before a test."""
from datetime import date, timedelta

from .agenda import fmt_day


def _twin_test(db, event):
    """Another entry for the very same test: same name, subject and day."""
    return db.execute(
        "SELECT id FROM events WHERE kind='test' AND id<>? AND title=? AND subject=? AND date=? ORDER BY id",
        (event["id"], event["title"], event["subject"], event["date"]),
    ).fetchone()


def remove_test_sessions(db, event, deleted=False) -> int:
    """Drop the unfinished study sessions of one test. `event` is the test as it was when they were planned."""
    twin = _twin_test(db, event) if deleted else None
    if twin:
        db.execute("UPDATE study_tasks SET event_id=? WHERE event_id=?", (twin["id"], event["id"]))
        return 0
    dropped = db.execute("DELETE FROM study_tasks WHERE completed=0 AND event_id=?", (event["id"],)).rowcount
    if deleted:
        # Finished sessions stay as history. 0 is never a test's id, so nothing can claim them later.
        db.execute("UPDATE study_tasks SET event_id=0 WHERE event_id=?", (event["id"],))
    return dropped


def link_old_sessions(db):
    """Link sessions saved before they carried their test's id.

    Tests were then told apart by name only, so when several share one, the sessions were planned
    for the oldest entry whose date they lead up to.
    """
    rows = [row for row in db.execute("SELECT id,title,subject,due_date FROM study_tasks WHERE event_id IS NULL").fetchall()
            if row["title"].startswith("Study for ")]
    if not rows:
        return
    tests = db.execute("SELECT id,title,subject,date FROM events WHERE kind='test' ORDER BY id").fetchall()
    for row in rows:
        named = [test for test in tests if row["title"].startswith(f"Study for {test['title']} (")
                 and row["subject"] == (test["subject"] or "General")]
        if len(named) > 1:
            due = date.fromisoformat(row["due_date"])
            named = [test for test in named if test["date"] and 1 <= (date.fromisoformat(test["date"]) - due).days <= 3]
        if named:
            db.execute("UPDATE study_tasks SET event_id=? WHERE id=?", (named[0]["id"], row["id"]))


def plan_for_test(db, event, today: date, now_iso: str):
    """Create short study sessions on the days before a test. Returns the days planned."""
    if event["kind"] != "test" or not event["date"] or _twin_test(db, event):
        return []
    linked = db.execute("SELECT title, completed FROM study_tasks WHERE event_id=?", (event["id"],)).fetchall()
    if any(not row["completed"] for row in linked):
        return []
    finished = [row["title"] for row in linked]
    test_day = date.fromisoformat(event["date"])
    days = [test_day - timedelta(days=gap) for gap in (3, 2, 1)]
    days = [day for day in days if day >= today]
    if not days and test_day > today:
        days = [today]
    # Two tests with one name get the date in their session names, so they can be told apart.
    shared = db.execute("SELECT 1 FROM events WHERE kind='test' AND id<>? AND title=?", (event["id"], event["title"])).fetchone()
    name = f"{event['title']} on {fmt_day(test_day)}" if shared else event["title"]
    created = []
    subject = event["subject"] or "General"
    for index, day in enumerate(days, start=1):
        part = f"({index} of {len(days)})"
        if any(title.endswith(part) for title in finished):
            continue
        db.execute(
            "INSERT INTO study_tasks(title,subject,due_date,estimated_minutes,created_at,event_id) VALUES(?,?,?,?,?,?)",
            (f"Study for {name} {part}", subject, day.isoformat(), 45, now_iso, event["id"]),
        )
        created.append(f"{fmt_day(day)}")
    return created
