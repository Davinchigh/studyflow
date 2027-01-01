"""Plain-text commands behind the assistant. No AI service is involved.

The assistant understands a fixed set of phrasings and says so when it does not.
"""
import re
from datetime import date, datetime, timedelta

from .agenda import WEEKDAY_SHORT, fmt_day, occurrences
from .sessions import plan_for_test, remove_test_sessions
from .when import extract_when

HELP = (
    "Here are messages I always understand:\n"
    "• class Statistics Mon Wed 9-11 in Room B2\n"
    "• test Database Systems on Friday 2pm\n"
    "• task Read chapter 5 for Statistics due tomorrow 40m\n"
    "• event Mid-semester break on 24 Nov\n"
    "• move SQL practice to Monday\n"
    "• done lecture notes\n"
    "• what's today · what's this week\n"
    "• undo (reverses my last change)"
)


def _title_case(text: str) -> str:
    """Title-case words, leaving all-caps tokens such as SQL unchanged."""
    return " ".join(word if word.isupper() else word[:1].upper() + word[1:] for word in text.split())


def _known_subject(db, text: str):
    """Match a subject already in the plan, including short forms such as stats."""
    subjects = [row[0] for row in db.execute(
        "SELECT DISTINCT subject FROM study_tasks UNION SELECT DISTINCT subject FROM events WHERE subject != ''")]
    lowered = text.lower()
    for subject in sorted(subjects, key=len, reverse=True):
        if subject and subject.lower() in lowered:
            return subject
    # Abbreviations keep the first letters and drop some later ones: "stats" -> Statistics,
    # "maths" -> Mathematics. Same first three letters, and every letter appears in order.
    def abbreviates(word, part):
        if word[:3] != part[:3]:
            return False
        rest = iter(part)
        return all(char in rest for char in word)
    words = [word for word in re.findall(r"[a-z]+", lowered) if len(word) >= 4]
    for subject in subjects:
        if any(abbreviates(word, part) for word in words for part in subject.lower().split()):
            return subject
    return None


def _find(rows, fragment: str):
    """Exact title first, then titles containing the whole phrase, then the phrase minus a
    trailing kind word ("the SQL task" -> "sql")."""
    full = re.sub(r"^(my|the)\s+", "", fragment.strip().lower())
    short = re.sub(r"\s+(task|test|exam|class|event)$", "", full)
    for candidate in (full, short):
        if len(candidate) < 2:
            continue
        exact = [row for row in rows if row["title"].lower() == candidate]
        if exact:
            return exact
        partial = [row for row in rows if candidate in row["title"].lower()]
        if partial:
            return partial
    return []


def _pick(matches, what: str):
    """Choose one match, or return a reply explaining why the name is unclear."""
    if not matches:
        return None, f"I couldn't find {what} matching that. Check the name and try again."
    if len({row["title"].lower() for row in matches}) == 1:
        # Same name more than once (a class on two weekdays, a repeated test): take the next one.
        dated = sorted(matches, key=lambda row: row.get("date") or row.get("due_date") or "9999")
        upcoming = [row for row in dated if (row.get("date") or row.get("due_date") or "") >= date.today().isoformat()]
        return (upcoming or dated)[0], None
    if len(matches) > 1:
        names = ", ".join(f"“{row['title']}”" for row in matches[:4])
        return None, f"That matches more than one: {names}. Use a longer part of the name."
    return matches[0], None


def _span(start, end):
    """A short time phrase for replies, empty when no start time was given."""
    return f" at {start}–{end}" if start and end else f" at {start}" if start else ""


def handle_message(db, message: str, today: date, now_iso: str):
    """Apply one plain-text command to the open plan and return a reply."""
    text = re.sub(r"\s+", " ", message).strip()
    lowered = text.lower()
    reply = lambda words, changed=False: {"reply": words, "changed": changed}

    if not text or re.match(r"^(help|\?|hi|hello|hey|what can you do)\b", lowered):
        return reply(HELP)

    natural = re.match(r"^(?:i have|i've got|ive got|there is|there's|we have)?\s*(?:an?\s+|my\s+|the\s+)?(.+?)\s+(test|exam|quiz|midterm)\b\s*(.*)$", text, re.I)
    if natural and natural.group(1).lower() not in ('a', 'an', 'my', 'the') and not re.match(r"^(add|create|new|schedule|test|exam|quiz|midterm|move|reschedule|push|shift|change|delete|remove|cancel|done|finished|completed|complete|mark|what|whats|show|list|task|todo|assignment|homework|remind|event|class|lecture|lab|tutorial|help|undo)\b", lowered):
        return handle_message(db, f"{natural.group(2)} {natural.group(1)} {natural.group(3)}", today, now_iso)

    events = [dict(row) for row in db.execute("SELECT * FROM events")]
    open_tasks = [dict(row) for row in db.execute("SELECT * FROM study_tasks WHERE completed=0")]

    query = re.match(r"^(?:what'?s|whats|what is|what do i have|show|list)?\s*(?:on\s+|my\s+|for\s+)?(today|tomorrow|this week|week|next|schedule|agenda)\b", lowered)
    if query:
        word = query.group(1)
        start = today + timedelta(days=1 if word == "tomorrow" else 0)
        span = 1 if word in ("today", "tomorrow") else 7
        items = occurrences(events, start, span)
        due = [task for task in open_tasks if start.isoformat() <= task["due_date"] < (start + timedelta(days=span)).isoformat()]
        if word == "next":
            now_time = datetime.now().strftime("%H:%M")
            upcoming = [item for item in items if item["date"] > today.isoformat() or (item["start_time"] or "24:00") >= now_time]
            if not upcoming:
                return reply("Nothing else is scheduled in the next 7 days.")
            item = upcoming[0]
            return reply(f"Next: {item['title']} on {fmt_day(date.fromisoformat(item['date']))}{_span(item['start_time'], item['end_time'])}.")
        if not items and not due:
            return reply("Nothing is scheduled then, and no tasks are due.")
        lines = [f"• {fmt_day(date.fromisoformat(item['date'])) + ' ' if span > 1 else ''}{item['start_time'] or 'All day'} {item['title']}" for item in items[:12]]
        lines += [f"• Due {fmt_day(date.fromisoformat(task['due_date']))}: {task['title']}" for task in due[:8]]
        return reply("\n".join(lines))

    lead = re.match(r"^(?:please\s+)?(?:add|create|new|schedule|i have|i've got|there is|there's)?\s*(?:an?\s+|my\s+)?(class|lecture|lab|tutorial|test|exam|quiz|midterm|event|task|todo|assignment|homework)\b[:\s]*(.*)$", lowered)
    remind = re.match(r"^remind me to\s+(.*)$", lowered)
    if lead or remind:
        word = "task" if remind else lead.group(1)
        offset = len(text) - len((remind.group(1) if remind else lead.group(2)))
        rest = text[offset:]
        info, leftover = extract_when(rest, today)

        if word in ("class", "lecture", "lab", "tutorial"):
            location = ""
            place = re.search(r"\b(?:in|room|venue)\s+(.+)$", leftover, re.I)
            if place:
                location, leftover = place.group(1).strip()[:120], leftover[:place.start()].strip()
            if not leftover or not info["weekdays"] or not info["start"]:
                return reply("To add a class I need a name, the day or days, and a time. For example: class Statistics Mon Wed 9-11 in Room B2")
            subject = _known_subject(db, leftover) or _title_case(leftover)
            title = _title_case(leftover) if word == "class" else f"{_title_case(leftover)} {word}"
            for weekday in info["weekdays"]:
                db.execute(
                    "INSERT INTO events(title,kind,subject,date,weekday,start_time,end_time,location,until,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (title[:120], "class", subject[:60], today.isoformat(), weekday, info["start"], info["end"], location, None, now_iso),
                )
            days = ", ".join(WEEKDAY_SHORT[weekday] for weekday in info["weekdays"])
            return reply(f"Added {title} every {days}{_span(info['start'], info['end'])}{' in ' + location if location else ''}.", True)

        if word in ("test", "exam", "quiz", "midterm"):
            if not info["date"]:
                return reply(f"When is the {word}? For example: {word} Statistics on Friday 2pm")
            leftover = re.sub(r"^(?:in|for|on|of)\s+", "", leftover, flags=re.I).strip()
            subject = _known_subject(db, leftover) or (_title_case(leftover) if leftover else "General")
            name = subject if subject != "General" and len(leftover) <= len(subject) else _title_case(leftover)
            title = f"{name} {word}" if leftover else word.capitalize()
            cursor = db.execute(
                "INSERT INTO events(title,kind,subject,date,weekday,start_time,end_time,location,until,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (title[:120], "test", subject[:60], info["date"].isoformat(), None, info["start"], info["end"], "", None, now_iso),
            )
            event = dict(db.execute("SELECT * FROM events WHERE id=?", (cursor.lastrowid,)).fetchone())
            planned = plan_for_test(db, event, today, now_iso)
            extra = f" I planned {len(planned)} study session{'s' if len(planned) != 1 else ''} before it: {', '.join(planned)}." if planned else ""
            return reply(f"Added {title} on {fmt_day(info['date'])}{_span(info['start'], info['end'])}.{extra}", True)

        if word == "event":
            if not leftover or not info["date"]:
                return reply("To add an event I need a name and a date. For example: event Mid-semester break on 24 Nov")
            db.execute(
                "INSERT INTO events(title,kind,subject,date,weekday,start_time,end_time,location,until,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (_title_case(leftover)[:120], "event", "", info["date"].isoformat(), None, info["start"], info["end"], "", None, now_iso),
            )
            return reply(f"Added {_title_case(leftover)} on {fmt_day(info['date'])}{_span(info['start'], info['end'])}.", True)

        # task
        subject = None
        for_subject = re.search(r"\bfor\s+(.+)$", leftover, re.I)
        if for_subject:
            subject = _known_subject(db, for_subject.group(1)) or _title_case(for_subject.group(1))
            leftover = leftover[:for_subject.start()].strip()
        if len(leftover) < 2:
            return reply("What is the task? For example: task Read chapter 5 for Statistics due tomorrow 40m")
        subject = subject or _known_subject(db, leftover) or "General"
        due = info["date"] or today
        minutes = min(600, max(5, info["minutes"] or 45))
        title = leftover[:1].upper() + leftover[1:]
        db.execute(
            "INSERT INTO study_tasks(title,subject,due_date,estimated_minutes,created_at) VALUES(?,?,?,?,?)",
            (title[:120], subject[:60], due.isoformat(), minutes, now_iso),
        )
        return reply(f"Added “{title}” for {subject}, due {fmt_day(due)}, {minutes} minutes planned.", True)

    move = re.match(r"^(?:move|reschedule|push|shift|change)\s+(.+?)\s+to\s+(.+)$", text, re.I)
    if move:
        info, _ = extract_when(move.group(2), today)
        if not info["date"]:
            return reply("I couldn't read that date. Try: move SQL practice to Monday")
        dated = [event for event in events if event["kind"] != "class"]
        target, problem = _pick(_find(dated, move.group(1)) or _find(open_tasks, move.group(1)), "a task, test or event")
        if problem:
            return reply(problem)
        if "due_date" in target:
            db.execute("UPDATE study_tasks SET due_date=? WHERE id=?", (info["date"].isoformat(), target["id"]))
        else:
            db.execute("UPDATE events SET date=?, start_time=COALESCE(?, start_time), end_time=CASE WHEN ? IS NULL THEN end_time ELSE ? END WHERE id=?",
                       (info["date"].isoformat(), info["start"], info["start"], info["end"], target["id"]))
            if target["kind"] == "test":
                remove_test_sessions(db, target)
                plan_for_test(db, dict(db.execute("SELECT * FROM events WHERE id=?", (target["id"],)).fetchone()), today, now_iso)
        return reply(f"Moved “{target['title']}” to {fmt_day(info['date'])}{_span(info['start'], info['end']) if 'due_date' not in target else ''}.", True)

    done = re.match(r"^(?:done|finished|completed|complete|mark)\s+(?:with\s+)?(.+?)(?:\s+(?:as\s+)?done)?$", text, re.I)
    if done:
        target, problem = _pick(_find(open_tasks, done.group(1)), "an open task")
        if problem:
            return reply(problem)
        db.execute("UPDATE study_tasks SET completed=1 WHERE id=?", (target["id"],))
        return reply(f"Marked “{target['title']}” as done.", True)

    remove = re.match(r"^(?:delete|remove|cancel)\s+(.+)$", text, re.I)
    if remove:
        target, problem = _pick(_find(events, remove.group(1)) or _find(open_tasks, remove.group(1)), "a task, class, test or event")
        if problem:
            return reply(problem)
        if "due_date" in target:
            db.execute("DELETE FROM study_tasks WHERE id=?", (target["id"],))
        elif target["kind"] == "test":
            # One test only: another with the same name is a different test.
            db.execute("DELETE FROM events WHERE id=?", (target["id"],))
            dropped = remove_test_sessions(db, target, deleted=True)
            when = f" on {fmt_day(date.fromisoformat(target['date']))}" if target["date"] else ""
            extra = f" and its {dropped} unfinished study session{'s' if dropped != 1 else ''}" if dropped else ""
            return reply(f"Removed “{target['title']}”{when}{extra}.", True)
        else:
            db.execute("DELETE FROM events WHERE title=? AND kind=?", (target["title"], target["kind"]))
        return reply(f"Removed “{target['title']}”.", True)

    return reply("I didn't understand that.\n" + HELP)
