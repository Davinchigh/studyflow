"""Classes, tests, calendar import, agenda, and confirmed timetable rows."""
from fastapi import APIRouter

from ..schemas import CalendarImport, EventCreate, TimetableItems
from ..services import events

router = APIRouter()


@router.get("/api/events")
def list_events():
    """List classes, tests, and calendar events."""
    return events.list_events()


@router.post("/api/events", status_code=201)
def create_event(event: EventCreate):
    """Add a class, test, or event. A test gets study sessions planned before it."""
    return events.create_event(event)


@router.put("/api/events/{event_id}")
def update_event(event_id: int, event: EventCreate):
    """Edit a class, test, or event. A moved test gets its study sessions re-planned."""
    return events.update_event(event_id, event)


@router.delete("/api/events/{event_id}", status_code=204)
def delete_event(event_id: int):
    """Remove a class, test, or event, and a test's unfinished study sessions."""
    events.delete_event(event_id)


@router.post("/api/events/import")
def import_calendar(payload: CalendarImport):
    """Import an iCalendar (.ics) export: weekly classes, tests, events."""
    return events.import_calendar(payload)


@router.get("/api/agenda")
def agenda(days: int = 7):
    """Dated agenda for the next N days, with weekly classes expanded."""
    return events.agenda(days)


@router.post("/api/events/batch", status_code=201)
def add_events(payload: TimetableItems):
    """Add the classes and tests a student confirmed after a photo was read."""
    return events.add_events(payload)
