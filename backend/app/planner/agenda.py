"""Expand stored classes, tests, and events into dated agenda rows."""
from datetime import date, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
WEEKDAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def fmt_day(day: date) -> str:
    """A short weekday and date, used in assistant replies and session names."""
    return f"{WEEKDAY_SHORT[day.weekday()]} {day.day} {day.strftime('%b')}"


def occurrences(events, start: date, days: int):
    """Expand stored events into dated occurrences for `days` days from `start`."""
    out = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        iso = day.isoformat()
        for event in events:
            if event["kind"] == "class" and event["weekday"] is not None:
                if event["weekday"] != day.weekday():
                    continue
                if event["date"] and iso < event["date"]:
                    continue
                if event["until"] and iso > event["until"]:
                    continue
            elif event["date"] != iso:
                continue
            out.append({
                "id": event["id"], "title": event["title"], "kind": event["kind"], "subject": event["subject"],
                "date": iso, "start_time": event["start_time"], "end_time": event["end_time"],
                "location": event["location"], "recurring": event["kind"] == "class" and event["weekday"] is not None,
            })
    out.sort(key=lambda item: (item["date"], item["start_time"] or "99:99", item["title"]))
    return out
