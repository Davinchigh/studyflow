"""Read an iCalendar (.ics) export into StudyFlow classes, tests, and events."""
import re
from datetime import date, datetime, timezone

ICS_DAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
TEST_WORDS = re.compile(r"\b(exam|test|quiz|midterm|mid-sem|finals?|assessment)\b", re.I)


def _unescape(value: str) -> str:
    """Turn iCalendar escaped commas, semicolons, and newlines back into plain text."""
    return value.replace("\\n", " ").replace("\\N", " ").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _ics_datetime(value: str):
    """Parse an iCalendar date or date-time. Returns (date, HH:MM or None)."""
    match = re.match(r"(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})?(Z)?)?", value.strip())
    if not match:
        return None, None
    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    try:
        if match.group(4) is None:
            return date(year, month, day), None
        moment = datetime(year, month, day, int(match.group(4)), int(match.group(5)))
    except ValueError:
        return None, None
    if match.group(7):  # UTC: show it in the server's local time
        moment = moment.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
    return moment.date(), moment.strftime("%H:%M")


def parse_ics(text: str):
    """Read VEVENTs from an iCalendar file. Weekly rules become classes; everything else is dated."""
    lines = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    events, current = [], None
    for line in lines:
        if line.strip() == "BEGIN:VEVENT":
            current = {}
        elif line.strip() == "END:VEVENT":
            if current is not None:
                events.extend(_ics_event(current))
            current = None
        elif current is not None and ":" in line:
            key, value = line.split(":", 1)
            current.setdefault(key.split(";", 1)[0].upper(), value)
    return events


def _ics_event(raw):
    """Turn one VEVENT into one or more StudyFlow entries."""
    title = _unescape(raw.get("SUMMARY", "")).strip()[:120] or "Untitled"
    day, start = _ics_datetime(raw.get("DTSTART", ""))
    if day is None:
        return []
    _, end = _ics_datetime(raw.get("DTEND", "")) if "DTEND" in raw else (None, None)
    if start is None:
        end = None
    rule = raw.get("RRULE", "").upper()
    location = _unescape(raw.get("LOCATION", "")).strip()[:120]
    base = {"title": title, "subject": "", "start_time": start, "end_time": end, "location": location}
    if "FREQ=WEEKLY" in rule:
        until = None
        until_match = re.search(r"UNTIL=(\d{4})(\d{2})(\d{2})", rule)
        if until_match:
            until = "-".join(until_match.groups())
        byday = re.search(r"BYDAY=([A-Z,]+)", rule)
        weekdays = [ICS_DAYS[code] for code in byday.group(1).split(",") if code in ICS_DAYS] if byday else []
        weekdays = weekdays or [day.weekday()]
        return [{**base, "kind": "class", "date": day.isoformat(), "weekday": weekday, "until": until} for weekday in weekdays]
    kind = "test" if TEST_WORDS.search(title) else "event"
    return [{**base, "kind": kind, "date": day.isoformat(), "weekday": None, "until": None}]
