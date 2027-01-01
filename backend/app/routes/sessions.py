"""Completed focus sessions."""
from fastapi import APIRouter

from ..schemas import FocusSessionCreate
from ..services import sessions

router = APIRouter()


@router.post("/api/sessions", status_code=201)
def create_focus_session(session: FocusSessionCreate):
    """Record a completed focus session. A retry with the same key is stored once."""
    return sessions.create_focus_session(session)
