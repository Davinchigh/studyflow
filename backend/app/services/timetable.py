"""Read a timetable photo or file. Nothing is saved until the student confirms."""
from datetime import date
import re

from fastapi import HTTPException

from .. import ai, config
from .. import workspaces

TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def clean_item(item, today):
    """Keep only well-formed classes and future tests from what the model read."""
    kind = item.get("kind")
    title = str(item.get("title") or "").strip()[:120]
    start = str(item.get("start_time") or "").strip()
    end = str(item.get("end_time") or "").strip()
    if kind not in ("class", "test") or len(title) < 2 or not TIME.match(start):
        return None
    clean = {"kind": kind, "title": title, "subject": str(item.get("subject") or "").strip()[:60] or title[:60],
             "start_time": start, "end_time": end if TIME.match(end) and end > start else None,
             "location": str(item.get("location") or "").strip()[:120], "weekday": None, "date": None}
    if kind == "class":
        weekday = item.get("weekday")
        if not isinstance(weekday, int) or not 0 <= weekday <= 6:
            return None
        clean["weekday"] = weekday
    else:
        try:
            day = date.fromisoformat(str(item.get("date") or ""))
        except ValueError:
            return None
        if day < today:
            return None
        clean["date"] = day.isoformat()
    return clean


def read_timetable_photo(payload, request):
    """Read classes and tests from a timetable photo. Nothing is saved: the app shows them for review first."""
    if not ai.available():
        raise HTTPException(status_code=503, detail="Reading timetable files isn't switched on yet. Add classes by hand or upload an .ics calendar file.")
    if not workspaces.take_ai_allowance(request, "photo"):
        raise HTTPException(status_code=429, detail=f"You've uploaded {config.AI_PHOTOS_PER_DAY} timetables today, the free daily limit. Try again tomorrow.")
    today = date.today()
    try:
        result = ai.read_timetable(payload.image, payload.mime, today)
    except ai.Unavailable:
        raise HTTPException(status_code=503, detail="The timetable reader is busy right now. Please try again in a minute.")
    items = [clean for clean in (clean_item(item, today) for item in result["items"][:80] if isinstance(item, dict)) if clean]
    note = result["note"]
    if not items and not note:
        note = "I couldn't find any classes or exams in that file. If it's a photo, try a clearer, straight-on one."
    return {"items": items, "note": note}
