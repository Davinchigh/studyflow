"""Timetable photo, PDF, and text uploads. Reading does not save anything."""
from fastapi import APIRouter, Request

from ..schemas import TimetablePhoto
from ..services import timetable

router = APIRouter()


@router.post("/api/timetable/photo")
def read_timetable_photo(payload: TimetablePhoto, request: Request):
    """Read classes and tests from a timetable photo. Nothing is saved: the app shows them for review first."""
    return timetable.read_timetable_photo(payload, request)
