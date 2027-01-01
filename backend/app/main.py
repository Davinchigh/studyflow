"""StudyFlow API entry. Builds the FastAPI app, middleware, and routers.

Business rules live in services and planner. This file only wires them together
so `uvicorn app.main:app` still starts the same process.
"""
from fastapi import FastAPI

from . import db as _db  # noqa: F401  # SQLite workspaces are created on import, as before
from .middleware import install
from .routes import account, assistant, events, health, insights, plan, sessions, tasks, timetable

app = FastAPI(title="Study Planner API", version="1.1.0")
install(app)
app.include_router(health.router)
app.include_router(account.router)
app.include_router(tasks.router)
app.include_router(sessions.router)
app.include_router(events.router)
app.include_router(plan.router)
app.include_router(insights.router)
app.include_router(assistant.router)
app.include_router(timetable.router)
