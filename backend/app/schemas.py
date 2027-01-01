"""Request bodies the API accepts.

Field limits live here so routes and services can assume titles, dates, and
payload sizes have already been checked.
"""
from datetime import date

from pydantic import BaseModel, ConfigDict, Field

Day = date  # EventCreate names a field `date`, which would shadow the type inside the class


class TaskCreate(BaseModel):
    """A new or edited study task."""

    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=2, max_length=120)
    subject: str = Field(min_length=2, max_length=60)
    due_date: date
    estimated_minutes: int = Field(ge=5, le=600)


class FocusSessionCreate(BaseModel):
    """A completed focus block. The session key makes a retry safe."""

    model_config = ConfigDict(str_strip_whitespace=True)

    session_key: str = Field(min_length=1, max_length=80)
    task_title: str = Field(min_length=2, max_length=120)
    subject: str = Field(min_length=2, max_length=60)
    duration_minutes: int = Field(ge=1, le=45)


class EventCreate(BaseModel):
    """A class, test, or one-off calendar entry."""

    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=2, max_length=120)
    kind: str = Field(pattern="^(class|test|event)$")
    subject: str = Field(default="", max_length=60)
    date: Day | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)
    start_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    end_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    location: str = Field(default="", max_length=120)
    plan_study: bool = True


class CalendarImport(BaseModel):
    """An iCalendar file as text. Capped so a huge export cannot fill a request."""

    content: str = Field(min_length=10, max_length=2_000_000)


class AssistantMessage(BaseModel):
    """One message typed to the assistant."""

    message: str = Field(min_length=1, max_length=500)


class TimetablePhoto(BaseModel):
    """A timetable upload as base64.

    A photo (shrunk by the app), a PDF up to about 3 MB, or a small text/CSV file.
    Stays under Vercel's 4.5 MB request limit.
    """

    image: str = Field(min_length=20, max_length=4_400_000)
    mime: str = Field(pattern=r"^(image/(jpeg|png|webp|heic|heif)|application/pdf|text/(plain|csv|html))$")


class TimetableItems(BaseModel):
    """Classes and tests the student confirmed after a photo was read."""

    items: list[EventCreate] = Field(min_length=1, max_length=80)
