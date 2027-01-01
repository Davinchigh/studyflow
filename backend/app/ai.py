"""Google Gemini, on its free tier, for the assistant and for reading timetable photos.

Uses the REST API through the standard library, so there is nothing extra to install.
Every caller has a fallback: when the key is missing, the daily free quota is used up,
or Google is slow, StudyFlow carries on with its own command parser.
"""
import base64
import json
import logging
import os
import urllib.error
import urllib.request
from datetime import date

from . import planner

logger = logging.getLogger("studyflow.ai")

API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"
# Tried in order. The second is the backup when the first is out of free quota or busy.
MODELS = [name.strip() for name in os.getenv("GEMINI_MODELS", "gemini-4-hydrogen,gemini-3.5-flash-lite").split(",") if name.strip()]
TIMEOUT_SECONDS = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "25"))
MAX_COMMANDS = 6


class Unavailable(Exception):
    """No model could answer (no key, quota used up, network or format problem)."""


def available() -> bool:
    """True when a Gemini API key is set, so callers may try the model."""
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


def _post(model: str, body: dict) -> dict:
    """Send one generateContent request and return the decoded JSON body."""
    request = urllib.request.Request(
        f"{API_ROOT}/{model}:generateContent",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": os.getenv("GEMINI_API_KEY", "").strip()},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return json.loads(response.read())


def _text_of(result: dict) -> str:
    """The model's answer text, skipping any thought parts."""
    candidates = result.get("candidates") or []
    if not candidates:
        raise ValueError("no candidates")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    return "".join(part.get("text", "") for part in parts if not part.get("thought"))


def generate(parts: list, schema: dict, system: str) -> dict:
    """Ask the first model that answers for JSON matching `schema`."""
    if not available():
        raise Unavailable("no key")
    body = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"responseFormat": {"text": {"mimeType": "APPLICATION_JSON", "schema": schema}}},
    }
    for model in MODELS:
        try:
            return json.loads(_text_of(_post(model, body)))
        except urllib.error.HTTPError as error:
            # 429: this model's free quota is used up for now. 5xx: Google is busy. Try the next one.
            logger.warning("Gemini %s answered %s", model, error.code)
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as error:
            logger.warning("Gemini %s failed: %s", model, error)
    raise Unavailable("no model answered")


COMMANDS_SCHEMA = {
    "type": "object",
    "properties": {
        "commands": {"type": "array", "items": {"type": "string"},
                     "description": "StudyFlow commands to run, in order. Empty when nothing should change."},
        "reply": {"type": "string",
                  "description": "One or two short, friendly sentences for the student. Empty when the commands say enough."},
    },
    "required": ["commands", "reply"],
}

COMMANDS_SYSTEM = """You turn a student's message into commands for StudyFlow, a study planner.
Reply only with JSON that matches the schema. Never invent plans the student did not mention.

Commands you can use (write dates as YYYY-MM-DD and times as 24-hour HH:MM):
- task <what to do> for <Subject> due <YYYY-MM-DD> <minutes>m
- test <Subject> on <YYYY-MM-DD> <HH:MM>   (add -<HH:MM> for an end time)
- quiz, exam or midterm <Subject> on <YYYY-MM-DD> <HH:MM>   (use whichever word the student used)
- class <Name> <Mon Tue Wed Thu Fri Sat Sun> <HH:MM>-<HH:MM> in <Room>   (weekly; list every day it meets)
- event <Name> on <YYYY-MM-DD>   (holidays, deadlines that are not study tasks, breaks)
- move <existing task, test or event name> to <YYYY-MM-DD>
- done <existing task name>
- delete <existing task, class, test or event name>
- what's today | what's tomorrow | what's this week | what's next

Rules:
- Work out real dates from today's date given below. "Friday" means the next Friday after today.
- Use the existing names given below when the student refers to something already in the plan.
- Subjects: reuse an existing subject when it matches (for example "stats" means Statistics). Use title case.
- If no time is given for a test, leave the time out. If no duration is given for a task, leave it out.
- If the student asks a question about their plan, use a "what's ..." command.
- Only use delete when the student clearly asks to remove or cancel something.
- If the message has nothing to plan (a greeting, thanks, a general study question), send no commands and
  answer briefly in "reply". You may give short, practical study advice, but you cannot see grades or files.
- If something needed is missing (for example a class with no time), send no command for it and ask for it in "reply".
- Keep "reply" short. Do not repeat what the commands will already confirm."""


def plan_commands(message: str, today: date, subjects, tasks, events) -> dict:
    """Ask Gemini to turn a free-text message into StudyFlow commands and a short reply."""
    context = (
        f"Today is {planner.WEEKDAYS[today.weekday()].capitalize()} {today.isoformat()}.\n"
        f"Existing subjects: {', '.join(subjects[:30]) or 'none'}.\n"
        f"Open tasks: {'; '.join(tasks[:40]) or 'none'}.\n"
        f"Classes, tests and events: {'; '.join(events[:40]) or 'none'}.\n\n"
        f"Student's message: {message}"
    )
    result = generate([{"text": context}], COMMANDS_SCHEMA, COMMANDS_SYSTEM)
    commands = [str(command).strip() for command in result.get("commands") or [] if str(command).strip()]
    return {"commands": commands[:MAX_COMMANDS], "reply": str(result.get("reply") or "").strip()[:600]}


TIMETABLE_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["class", "test"]},
                    "title": {"type": "string", "description": "Course or exam name as written, tidied up."},
                    "subject": {"type": "string", "description": "The subject, short, title case."},
                    "weekday": {"type": "integer", "description": "Classes only. 0 = Monday ... 6 = Sunday."},
                    "date": {"type": "string", "description": "Tests only. YYYY-MM-DD."},
                    "start_time": {"type": "string", "description": "24-hour HH:MM."},
                    "end_time": {"type": "string", "description": "24-hour HH:MM, or empty."},
                    "location": {"type": "string", "description": "Room or venue, or empty."},
                },
                "required": ["kind", "title", "subject", "start_time"],
            },
        },
        "note": {"type": "string", "description": "One short sentence if the image is not a timetable or parts were unreadable. Otherwise empty."},
    },
    "required": ["items", "note"],
}

TIMETABLE_SYSTEM = """You read student timetables and exam timetables: photos, screenshots, PDFs or plain text.
Reply only with JSON that matches the schema.
- A weekly class becomes one item per day it meets (kind "class", weekday 0 = Monday).
- An exam or test with a calendar date becomes kind "test" with that date. Work out the year from today's date below.
- Times are 24-hour HH:MM. Convert "2pm" to "14:00". If a slot spans several rows, use its full start and end.
- Copy course codes and names as written, but tidy capitals. Put course codes before the name, e.g. "STAT 201 Statistics".
- Do not guess. Leave out anything you cannot read clearly, and say so in "note".
- If the file is not a timetable, return no items and explain in "note"."""


def read_timetable(image_b64: str, mime: str, today: date) -> dict:
    """Ask Gemini to read classes and tests from a photo, PDF, or text timetable."""
    ask = {"text": f"Today is {today.isoformat()}. Read every class and exam in this timetable."}
    if mime.startswith("text/"):
        # Text files go in as text: it's what every model accepts, and it's cheaper.
        try:
            text = base64.b64decode(image_b64, validate=True).decode("utf-8", errors="replace")
        except ValueError as error:
            raise Unavailable("bad text file") from error
        parts = [{"text": "The timetable file:\n\n" + text[:60_000]}, ask]
    else:
        parts = [{"inline_data": {"mime_type": mime, "data": image_b64}}, ask]
    result = generate(parts, TIMETABLE_SCHEMA, TIMETABLE_SYSTEM)
    return {"items": result.get("items") or [], "note": str(result.get("note") or "").strip()[:300]}
