"""Environment settings for the API.

Every other module reads limits, paths, and origins from here, so a test or a
deploy can change one value without hunting through route code.
"""
import os
import re
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
# Single-database path, used by local scripts and tests that call the functions directly.
DB_PATH = Path(os.getenv("STUDY_DB_PATH", str(BACKEND_DIR / "study_planner.db")))
# Each tester's browser gets its own workspace: a separate SQLite file named by a random id.
DATA_DIR = Path(os.getenv("STUDY_DATA_DIR", str(BACKEND_DIR / "data")))
ALLOWED_ORIGINS = [origin.strip() for origin in os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if origin.strip()]
MAX_WORKSPACES = int(os.getenv("MAX_WORKSPACES", "1000"))
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "240"))
# One visitor must not be able to fill every workspace: each network may start only so many new
# workspaces a day (enough for a classroom on one Wi-Fi), and when the cap is reached, unsaved workspaces left unopened this long are freed.
NEW_WORKSPACES_PER_IP_PER_DAY = int(os.getenv("NEW_WORKSPACES_PER_IP_PER_DAY", "40"))
WORKSPACE_IDLE_DAYS = int(os.getenv("WORKSPACE_IDLE_DAYS", "30"))
# Daily allowances for the free Gemini quota, per plan and per network, so one person can't use it up for everyone.
AI_MESSAGES_PER_DAY = int(os.getenv("AI_MESSAGES_PER_DAY", "40"))
AI_PHOTOS_PER_DAY = int(os.getenv("AI_PHOTOS_PER_DAY", "6"))
# Hosted: a Postgres URL (e.g. Neon). Each workspace is then a schema instead of a SQLite file.
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
WORKSPACE_ID = re.compile(r"^[a-f0-9]{32}$")
