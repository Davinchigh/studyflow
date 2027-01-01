"""Clear a plan or load the sample week."""
from fastapi import APIRouter

from ..services import plan

router = APIRouter()


@router.post("/api/plan/clear")
def clear_plan():
    """Remove every task, session and timetable entry so the student starts with a blank plan."""
    return plan.clear_plan()


@router.post("/api/demo/reset")
def reset_demo():
    """Replace all data with a sample week dated relative to today."""
    return plan.reset_demo()
