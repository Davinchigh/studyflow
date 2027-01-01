"""Liveness check. This path skips the workspace gate."""
from fastapi import APIRouter

router = APIRouter()


@router.get("/api/health")
def health():
    """Return ok when the API process is running."""
    return {"status": "ok"}
