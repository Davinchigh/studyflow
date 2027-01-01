"""Plain-text and Gemini-backed assistant messages."""
from fastapi import APIRouter, Request

from ..schemas import AssistantMessage
from ..services import assistant

router = APIRouter()


@router.post("/api/assistant")
def assistant_message(payload: AssistantMessage, request: Request):
    """Plain-text commands that update the plan. undo reverses the last change."""
    return assistant.reply_to(payload, request)
