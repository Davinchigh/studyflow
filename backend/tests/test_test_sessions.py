"""Study sessions belong to one test, even when two tests share a name."""
import sqlite3
import tempfile
import unittest
import uuid
from datetime import date, timedelta
from pathlib import Path

from test_routes_and_planner import call  # sets up the temporary database first
from app import config, db as database_mod, middleware

TODAY = date.today()
FIRST, SECOND = TODAY + timedelta(days=6), TODAY + timedelta(days=5)


@unittest.skipIf(config.DATABASE_URL, "route tests use the local SQLite mode")
class SameNamedTestTests(unittest.TestCase):
    def setUp(self):
        self.workspace = uuid.uuid4().hex
        middleware._hits.clear()
        self.assertEqual(self.api("POST", "/api/plan/clear")[0], 200)

    def api(self, method, path, body=None):
        return call(method, path, self.workspace, body)

    def add(self, day, **extra):
        status, event = self.api("POST", "/api/events", {"title": "Statistics test", "kind": "test",
                                                         "subject": "Statistics", "date": day.isoformat(), **extra})
        self.assertEqual(status, 201)
        return event

    def sessions(self, event):
        return [t for t in self.api("GET", "/api/tasks")[1] if t["event_id"] == event["id"]]

    def test_each_test_gets_its_own_sessions_with_distinct_names(self):
        first, second = self.add(FIRST), self.add(SECOND)
        self.assertEqual(len(second["planned_sessions"]), 3)
        self.assertEqual(len(self.sessions(first)), 3)
        self.assertEqual(len(self.sessions(second)), 3)
        titles = [t["title"] for t in self.api("GET", "/api/tasks")[1]]
        self.assertEqual(len(titles), len(set(titles)))

    def test_deleting_one_leaves_the_other(self):
        first, second = self.add(FIRST), self.add(SECOND)
        self.assertEqual(self.api("DELETE", f"/api/events/{second['id']}")[0], 204)
        self.assertEqual(len(self.sessions(first)), 3)
        self.assertEqual(len(self.api("GET", "/api/tasks")[1]), 3)

    def test_moving_one_replans_only_that_one(self):
        first, second = self.add(FIRST), self.add(SECOND)
        before = sorted(t["id"] for t in self.sessions(first))
        body = {"title": "Statistics test", "kind": "test", "subject": "Statistics",
                "date": (TODAY + timedelta(days=9)).isoformat()}
        self.assertEqual(self.api("PUT", f"/api/events/{second['id']}", body)[0], 200)
        self.assertEqual(sorted(t["id"] for t in self.sessions(first)), before)
        self.assertEqual(len(self.sessions(second)), 3)

    def test_saving_a_test_again_adds_nothing(self):
        first, second = self.add(FIRST), self.add(SECOND)
        body = {"title": "Statistics test", "kind": "test", "subject": "Statistics", "date": FIRST.isoformat(),
                "location": "Room B2"}
        self.api("PUT", f"/api/events/{first['id']}", body)
        self.assertEqual(len(self.api("GET", "/api/tasks")[1]), 6)

    def test_the_same_test_entered_twice_is_planned_once(self):
        first, twin = self.add(FIRST), self.add(FIRST)
        self.assertEqual(twin["planned_sessions"], [])
        self.api("DELETE", f"/api/events/{first['id']}")
        self.assertEqual(len(self.sessions(twin)), 3)

    def test_a_quiz_is_called_a_quiz_and_still_gets_sessions(self):
        reply = self.api("POST", "/api/assistant", {"message": f"quiz Statistics on {SECOND.isoformat()} 14:00"})[1]
        self.assertIn("Added Statistics quiz", reply["reply"])
        event = self.api("GET", "/api/events")[1][0]
        self.assertEqual((event["title"], event["kind"]), ("Statistics quiz", "test"))
        self.assertEqual(len(self.sessions(event)), 3)

    def test_the_assistant_plans_and_removes_only_the_one_meant(self):
        self.add(FIRST)
        reply = self.api("POST", "/api/assistant", {"message": f"test Statistics on {SECOND.isoformat()} 14:00"})[1]
        self.assertIn("I planned 3 study sessions", reply["reply"])
        self.api("POST", "/api/assistant", {"message": "delete Statistics test"})
        events = self.api("GET", "/api/events")[1]
        self.assertEqual([e["date"] for e in events], [FIRST.isoformat()])
        self.assertEqual([t["event_id"] for t in self.api("GET", "/api/tasks")[1]], [events[0]["id"]] * 3)


@unittest.skipIf(config.DATABASE_URL, "the Postgres version is in test_postgres_setup.py")
class OldPlanTests(unittest.TestCase):
    def test_a_plan_saved_before_the_link_keeps_its_rows_and_gains_it(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.db"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE study_tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, subject TEXT NOT NULL,"
                       " due_date TEXT NOT NULL, estimated_minutes INTEGER NOT NULL, completed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)")
            db.execute("CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, kind TEXT NOT NULL,"
                       " subject TEXT NOT NULL DEFAULT '', date TEXT, weekday INTEGER, start_time TEXT, end_time TEXT,"
                       " location TEXT NOT NULL DEFAULT '', until TEXT, created_at TEXT NOT NULL)")
            for day in (FIRST, SECOND):  # the older test owns the sessions; the newer one never got any
                db.execute("INSERT INTO events(title,kind,subject,date,created_at) VALUES('Statistics test','test','Statistics',?,'x')", (day.isoformat(),))
            for index in (1, 2, 3):
                db.execute("INSERT INTO study_tasks(title,subject,due_date,estimated_minutes,created_at) VALUES(?,?,?,45,'x')",
                           (f"Study for Statistics test ({index} of 3)", "Statistics", (FIRST - timedelta(days=4 - index)).isoformat()))
            db.execute("INSERT INTO study_tasks(title,subject,due_date,estimated_minutes,created_at) VALUES('Own task','Statistics',?,30,'x')", (TODAY.isoformat(),))
            db.commit()
            db.close()
            for _ in range(2):  # a second start changes nothing
                database_mod._create_workspace(path, seed=False)
            db = sqlite3.connect(path)
            self.assertEqual([row[0] for row in db.execute("SELECT event_id FROM study_tasks ORDER BY id")], [1, 1, 1, None])
            db.close()


if __name__ == "__main__":
    unittest.main()
