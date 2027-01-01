"""Study planner rules, API routes and saved-plan access. Requests go straight to the ASGI app."""
import asyncio
import json
import os
import tempfile
import unittest
import uuid
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

_tmp = tempfile.TemporaryDirectory()
os.environ.setdefault("STUDY_DB_PATH", str(Path(_tmp.name) / "main.db"))
os.environ.setdefault("STUDY_DATA_DIR", str(Path(_tmp.name) / "data"))
# These tests run on SQLite. This module can be the first to import the app (test_ai imports it),
# so keep any Postgres URL for test_postgres_setup.py before blanking it.
os.environ.setdefault("STUDYFLOW_TEST_DATABASE_URL", os.environ.get("DATABASE_URL", ""))
os.environ["DATABASE_URL"] = ""

from app import auth, config, middleware, planner, workspaces  # noqa: E402
from app.main import app  # noqa: E402

TODAY = date.today()


def call(method, path, workspace, body=None, token=None, limit=10**6):
    """One request through the whole app. Returns (status, decoded body)."""
    sent = []
    payload = json.dumps(body).encode() if body is not None else b""
    headers = [(b"x-workspace", workspace.encode()), (b"content-type", b"application/json")]
    if token:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    route, _, query = path.partition("?")
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
             "path": route, "raw_path": route.encode(), "query_string": query.encode(), "headers": headers,
             "client": ("198.51.100.7", 1), "server": ("test", 80), "root_path": ""}

    async def receive():
        return {"type": "http.request", "body": payload, "more_body": False}

    async def send(message):
        sent.append(message)

    # Every test starts fresh workspaces from this one address, so the daily allowance is lifted by default.
    with mock.patch.object(config, "NEW_WORKSPACES_PER_IP_PER_DAY", limit):
        asyncio.run(app(scope, receive, send))
    text = b"".join(m.get("body", b"") for m in sent[1:])
    return sent[0]["status"], (json.loads(text) if text else None)


@unittest.skipIf(config.DATABASE_URL, "route tests use the local SQLite mode")
class ApiTests(unittest.TestCase):
    def setUp(self):
        self.workspace = uuid.uuid4().hex
        middleware._hits.clear()

    def api(self, method, path, body=None):
        return call(method, path, self.workspace, body)

    def test_a_task_can_be_created_completed_and_deleted(self):
        status, task = self.api("POST", "/api/tasks", {"title": "Revise joins", "subject": "Databases",
                                                       "due_date": TODAY.isoformat(), "estimated_minutes": 30})
        self.assertEqual(status, 201)
        self.assertTrue(self.api("PATCH", f"/api/tasks/{task['id']}/complete")[1]["completed"])
        self.assertEqual(self.api("DELETE", f"/api/tasks/{task['id']}")[0], 204)
        self.assertEqual(self.api("DELETE", f"/api/tasks/{task['id']}")[0], 404)

    def test_a_new_plan_has_the_sample_week_and_can_be_cleared_for_good(self):
        self.assertGreater(len(self.api("GET", "/api/tasks")[1]), 0)
        self.assertEqual(self.api("POST", "/api/plan/clear")[0], 200)
        self.assertEqual(self.api("GET", "/api/tasks")[1], [])
        self.assertEqual(self.api("GET", "/api/events")[1], [])
        # A new server instance opening this plan must not put the sample week back.
        workspaces._ready.clear()
        self.assertEqual(self.api("GET", "/api/tasks")[1], [])
        self.assertEqual(self.api("POST", "/api/demo/reset")[0], 200)
        self.assertGreater(len(self.api("GET", "/api/tasks")[1]), 0)

    def test_invalid_input_is_refused(self):
        status, _ = self.api("POST", "/api/tasks", {"title": "x", "subject": "D",
                                                    "due_date": "soon", "estimated_minutes": 0})
        self.assertEqual(status, 422)

    def test_a_retried_focus_session_is_counted_once(self):
        before = self.api("GET", "/api/insights")[1]["focus_minutes_total"]
        session = {"session_key": "abc", "task_title": "Revise joins", "subject": "Databases",
                   "duration_minutes": 25}
        self.api("POST", "/api/sessions", session)
        self.api("POST", "/api/sessions", session)
        self.assertEqual(self.api("GET", "/api/insights")[1]["focus_minutes_total"], before + 25)

    def test_a_test_gets_study_sessions_before_it(self):
        day = TODAY + timedelta(days=10)
        status, _ = self.api("POST", "/api/events", {"title": "Algebra test", "kind": "test",
                                                     "subject": "Algebra", "date": day.isoformat()})
        self.assertEqual(status, 201)
        due = sorted(t["due_date"] for t in self.api("GET", "/api/tasks")[1]
                     if t["title"].startswith("Study for Algebra test"))
        self.assertEqual(due, [(day - timedelta(days=gap)).isoformat() for gap in (3, 2, 1)])


@unittest.skipIf(config.DATABASE_URL, "route tests use the local SQLite mode")
class SavedPlanAccessTests(unittest.TestCase):
    """Token verification itself (signatures) is not covered: user_from_header is replaced."""

    def setUp(self):
        self.workspace = uuid.uuid4().hex
        middleware._hits.clear()

        def user_from_header(header):
            if header == "Bearer expired":
                raise auth.InvalidToken("expired")
            return header.removeprefix("Bearer ") or None

        patch = mock.patch.object(auth, "user_from_header", user_from_header)
        patch.start()
        self.addCleanup(patch.stop)

    def api(self, method, path, token=None, **options):
        return call(method, path, self.workspace, token=token, **options)

    def test_a_saved_plan_opens_only_for_its_owner(self):
        self.assertEqual(self.api("GET", "/api/tasks")[0], 200)
        self.assertEqual(self.api("POST", "/api/account/claim")[0], 401)
        owner = f"owner-{self.workspace}"
        self.assertEqual(self.api("POST", "/api/account/claim", owner)[0], 200)
        self.assertEqual(self.api("GET", "/api/tasks", owner)[0], 200)
        for token in (None, "someone-else"):
            status, body = self.api("GET", "/api/tasks", token)
            self.assertEqual((status, body["code"]), (403, "owned"))
        self.assertEqual(self.api("POST", "/api/account/claim", "someone-else")[0], 409)

    def test_signing_in_still_works_when_the_network_is_out_of_new_plans(self):
        self.assertEqual(self.api("GET", "/api/tasks", limit=0)[0], 429)
        # Asking about the account only reads, so it must work and must not start a plan.
        self.assertEqual(self.api("GET", "/api/account", limit=0)[0], 200)
        self.assertFalse(workspaces._workspace_exists(self.workspace))
        call("GET", "/api/tasks", uuid.uuid4().hex)
        # This network's allowance of one is used up, but a signed-in person has their own.
        self.assertEqual(self.api("GET", "/api/tasks", limit=1)[0], 429)
        self.assertEqual(self.api("POST", "/api/account/claim", f"new-{self.workspace}", limit=1)[0], 200)

    def test_an_expired_sign_in_is_reported(self):
        status, body = call("GET", "/api/tasks", self.workspace, token="expired")
        self.assertEqual((status, body["code"]), (401, "signed_out"))


class PlannerTests(unittest.TestCase):
    def test_a_weekly_calendar_entry_becomes_a_class_on_each_day(self):
        text = "\n".join(["BEGIN:VEVENT", "SUMMARY:Statistics lecture", "DTSTART:20261130T090000",
                          "DTEND:20261130T110000", "RRULE:FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20261220", "END:VEVENT"])
        events = planner.parse_ics(text)
        self.assertEqual([(e["kind"], e["weekday"], e["until"]) for e in events],
                         [("class", 0, "2026-12-20"), ("class", 2, "2026-12-20")])

    def test_an_exam_is_recognised_as_a_test(self):
        text = "BEGIN:VEVENT\nSUMMARY:Database exam\nDTSTART:20261204T140000\nEND:VEVENT"
        self.assertEqual(planner.parse_ics(text)[0]["kind"], "test")

    def test_agenda_repeats_a_class_only_on_its_weekday(self):
        monday = date(2026, 11, 30)
        event = {"id": 1, "title": "Lab", "kind": "class", "subject": "", "date": monday.isoformat(),
                 "weekday": 0, "until": None, "start_time": "09:00", "end_time": None, "location": ""}
        days = [o["date"] for o in planner.occurrences([event], monday, 15)]
        self.assertEqual(days, ["2026-11-30", "2026-12-07", "2026-12-14"])


if __name__ == "__main__":
    unittest.main()
