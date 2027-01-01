"""Assistant messages: undo, optional Gemini commands, and the plain-text parser."""
from datetime import date, datetime, timezone
import json
import re

from .. import ai, planner
from ..db import database
from .. import workspaces

# Messages that already read as a StudyFlow command go straight to the parser: faster, and they save free AI quota.
COMMAND_START = re.compile(
    r"^\s*(help|\?|class|lecture|lab|tutorial|test|exam|quiz|midterm|event|task|todo|move|reschedule|done|"
    r"delete|remove|what'?s|whats|this week|today|tomorrow|next)\b", re.I)


def snapshot(db):
    """JSON of the current tasks and events, kept so one undo can restore them."""
    return json.dumps({
        "study_tasks": [dict(row) for row in db.execute("SELECT * FROM study_tasks")],
        "events": [dict(row) for row in db.execute("SELECT * FROM events")],
    })


def restore(db, snapshot_text):
    """Put tasks and events back from a snapshot taken before the last assistant change."""
    data = json.loads(snapshot_text)
    for table in ("study_tasks", "events"):
        db.execute(f"DELETE FROM {table}")
        for row in data[table]:
            columns = ",".join(row)
            db.execute(f"INSERT INTO {table}({columns}) VALUES({','.join('?' * len(row))})", tuple(row.values()))
        if hasattr(db, "reset_ids"):
            db.reset_ids(table)
    planner.link_old_sessions(db)  # an undo saved before the link existed restores rows without it


def run_commands(db, commands, today, now_iso):
    """Run Gemini's command list, skipping lines the parser does not understand."""
    replies, changed = [], False
    for command in commands:
        result = planner.handle_message(db, command, today, now_iso)
        if result["reply"].startswith("I didn't understand"):
            continue
        replies.append(result["reply"])
        changed = changed or result["changed"]
    return replies, changed


def reply_to(payload, request):
    """Answer one assistant message and record an undo snapshot when the plan changed."""
    now_iso = datetime.now(timezone.utc).isoformat()
    today = date.today()
    with database() as db:
        if re.match(r"^\s*(undo|undo that|take that back|revert)\s*[.!]?\s*$", payload.message, re.I):
            saved = db.execute("SELECT * FROM assistant_undo WHERE id=1").fetchone()
            if saved is None:
                return {"reply": "There's nothing to undo.", "changed": False, "undoable": False}
            restore(db, saved["snapshot"])
            db.execute("DELETE FROM assistant_undo")
            return {"reply": f"Undone: {saved['label']}", "changed": True, "undoable": False}
        # Keep the plan as it was before this message, so one undo can put it back.
        before = snapshot(db)
        result = None
        if ai.available() and not COMMAND_START.match(payload.message):
            if not workspaces.take_ai_allowance(request, "message"):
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
                    replies, changed = run_commands(db, planned["commands"], today, now_iso)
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
