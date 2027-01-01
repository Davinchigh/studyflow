"""Workload, completion, and recorded focus summaries."""
from fastapi import APIRouter

from ..services import insights as insights_service

router = APIRouter()


@router.get("/api/insights")
def insights():
    """Return workload, completion, subject, deadline, and focus summaries."""
    return insights_service.insights()
