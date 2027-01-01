"""Pull dates, weekdays, times, and durations out of a student message."""
import re
from datetime import date, timedelta

from .agenda import WEEKDAYS

MONTHS = {name: index + 1 for index, name in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def _clock(hour: int, minute: int, suffix):
    """Turn an hour, minute, and optional am/pm into HH:MM, or None if it is not a real time."""
    suffix = (suffix or "").lower()
    if suffix == "pm" and hour < 12:
        hour += 12
    if suffix == "am" and hour == 12:
        hour = 0
    if not suffix and 1 <= hour <= 7:  # "class 2-4" means the afternoon
        hour += 12
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


_T = r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?"
TIME_RANGE = re.compile(rf"\b(?:from\s+)?{_T}\s*(?:-|–|to|until|till)\s*{_T}(?![\d/])", re.I)
TIME_ONE = re.compile(r"\b(?:at\s+)?(?:(\d{1,2}):(\d{2})\s*(am|pm)?|(\d{1,2})\s*(am|pm))\b", re.I)
DURATION = re.compile(r"\b(\d+(?:\.\d+)?)\s*(minutes?|mins?|m|hours?|hrs?|h)\b", re.I)


def extract_when(text: str, today: date):
    """Pull date, weekdays, times and duration out of a message. Returns (info, leftover text)."""
    info = {"date": None, "weekdays": [], "start": None, "end": None, "minutes": None}
    work = f" {text} "

    def take(pattern, handler, flags=re.I):
        nonlocal work
        match = re.search(pattern, work, flags)
        if match and handler(match) is not False:
            work = work[:match.start()] + " " + work[match.end():]
            return True
        return False

    def on_iso(match):
        try:
            info["date"] = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return False

    def on_day_month(day_text, month_text):
        month = MONTHS.get(month_text[:3].lower())
        try:
            candidate = date(today.year, month, int(day_text))
        except (ValueError, TypeError):
            return False
        if candidate < today - timedelta(days=30):
            candidate = candidate.replace(year=today.year + 1)
        info["date"] = candidate

    def on_slash(match):
        try:
            candidate = date(today.year, int(match.group(2)), int(match.group(1)))
        except ValueError:
            return False
        if candidate < today - timedelta(days=30):
            candidate = candidate.replace(year=today.year + 1)
        info["date"] = candidate

    def on_ordinal(day_text):
        day_number = int(day_text)
        year, month = today.year, today.month
        for _ in range(2):
            try:
                candidate = date(year, month, day_number)
            except ValueError:
                candidate = None
            if candidate and candidate >= today:
                info["date"] = candidate
                return None
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        return False

    month_names = "jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
    (take(r"\b(\d{4})-(\d{2})-(\d{2})\b", on_iso)
     or take(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({month_names})\b", lambda m: on_day_month(m.group(1), m.group(2)))
     or take(rf"\b({month_names})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", lambda m: on_day_month(m.group(2), m.group(1)))
     or take(r"\b(\d{1,2})/(\d{1,2})\b", on_slash)
     or take(r"\b(?:on\s+)?the\s+(\d{1,2})(?:st|nd|rd|th)\b", lambda m: on_ordinal(m.group(1))))

    def on_duration(match):
        amount = float(match.group(1))
        info["minutes"] = int(round(amount * 60)) if match.group(2).lower().startswith("h") else int(amount)
    take(DURATION.pattern, on_duration)

    def on_range(match):
        start = _clock(int(match.group(1)), int(match.group(2) or 0), match.group(3) or match.group(6))
        end = _clock(int(match.group(4)), int(match.group(5) or 0), match.group(6))
        if not start or not end:
            return False
        if end <= start and not match.group(6):  # "11-1" runs past noon
            hour = int(end[:2]) + 12
            end = f"{hour:02d}{end[2:]}" if hour < 24 else end
        info["start"], info["end"] = start, end
    if not take(TIME_RANGE.pattern, on_range):
        def on_time(match):
            if match.group(1) is not None:
                value = _clock(int(match.group(1)), int(match.group(2)), match.group(3))
            else:
                value = _clock(int(match.group(4)), 0, match.group(5))
            if not value:
                return False
            info["start"] = value
        if not take(TIME_ONE.pattern, on_time):
            def on_bare_hour(match):
                value = _clock(int(match.group(1)), 0, None)
                if not value:
                    return False
                info["start"] = value
            take(r"\bat\s+(\d{1,2})\b(?!\s*(?:st|nd|rd|th|/|\d))", on_bare_hour)

    if info["date"] is None:
        def on_relative(match):
            word = match.group(1).lower()
            info["date"] = today + timedelta(days={"today": 0, "tonight": 0, "tomorrow": 1}[word])
        if not take(r"\b(today|tonight|tomorrow)\b", on_relative):
            take(r"\bin\s+(\d{1,2})\s+days?\b", lambda m: info.__setitem__("date", today + timedelta(days=int(m.group(1)))))

    day_names = "|".join(f"{name}s?|{name[:3]}s?" for name in WEEKDAYS) + "|tues|thur|thurs"
    while True:
        found = re.search(rf"\b(?:next\s+|every\s+|on\s+)?({day_names})\b", work, re.I)
        if not found:
            break
        index = [name[:3] for name in WEEKDAYS].index(found.group(1)[:3].lower())
        if index not in info["weekdays"]:
            info["weekdays"].append(index)
        work = work[:found.start()] + " " + work[found.end():]
    if info["date"] is None and info["weekdays"]:
        ahead = (info["weekdays"][0] - today.weekday()) % 7 or 7
        info["date"] = today + timedelta(days=ahead)

    work = re.sub(r"\b(on|at|due|by|and|every|from|is|are|will be|it's)\s*(?=\s|$)", " ", work, flags=re.I)
    work = re.sub(r"[\s,;:.!]+", " ", work).strip(" -")
    return info, work


