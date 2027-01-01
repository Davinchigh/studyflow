"""Insight totals keep estimated work and recorded focus time as separate measures."""
import unittest
from datetime import date, timedelta

from app.services.insights import build_insights

TODAY = date(2026, 3, 10)


def task(**fields):
    """A study_tasks row with the columns build_insights reads."""
    row = {"title": "Task", "subject": "Statistics", "due_date": TODAY.isoformat(),
           "estimated_minutes": 30, "completed": 0}
    row.update(fields)
    return row


def session(**fields):
    """A focus_sessions row with the columns build_insights reads."""
    row = {"subject": "Statistics", "duration_minutes": 25, "completed_at": f"{TODAY.isoformat()}T10:00:00"}
    row.update(fields)
    return row


class InsightsTests(unittest.TestCase):
    def test_an_empty_plan_has_zero_totals(self):
        result = build_insights([], [], TODAY)
        self.assertEqual(result["total_tasks"], 0)
        self.assertEqual(result["completion_rate"], 0)
        self.assertEqual(result["estimated_minutes_left"], 0)
        self.assertEqual(result["focus_minutes_total"], 0)
        self.assertEqual(len(result["week"]), 7)
        self.assertEqual(len(result["study_time_week"]), 7)

    def test_overdue_and_due_soon_ignore_completed_tasks(self):
        rows = [
            task(due_date=(TODAY - timedelta(days=1)).isoformat(), estimated_minutes=40),
            task(due_date=TODAY.isoformat(), estimated_minutes=20),
            task(due_date=(TODAY + timedelta(days=3)).isoformat(), estimated_minutes=15),
            task(due_date=(TODAY + timedelta(days=4)).isoformat(), estimated_minutes=10),
            task(due_date=(TODAY - timedelta(days=2)).isoformat(), completed=1, estimated_minutes=50),
        ]
        result = build_insights(rows, [], TODAY)
        self.assertEqual(result["overdue"], 1)
        self.assertEqual(result["due_soon"], 2)
        self.assertEqual(result["estimated_minutes_left"], 85)
        self.assertEqual(result["completed_tasks"], 1)
        self.assertEqual(result["completion_rate"], 20)

    def test_studied_minutes_come_from_sessions_not_estimates(self):
        rows = [task(estimated_minutes=90)]
        sessions = [session(duration_minutes=25), session(subject="History", duration_minutes=15)]
        result = build_insights(rows, sessions, TODAY)
        stats = result["subjects"][0]
        self.assertEqual(stats["planned_minutes"], 90)
        self.assertEqual(stats["studied_minutes"], 25)
        self.assertEqual(result["focus_minutes_total"], 40)
        self.assertEqual(result["focus_minutes_week"], 40)

    def test_the_week_ahead_counts_open_work_by_due_date(self):
        tomorrow = TODAY + timedelta(days=1)
        rows = [task(due_date=tomorrow.isoformat(), estimated_minutes=45),
                task(due_date=tomorrow.isoformat(), estimated_minutes=15, completed=1)]
        result = build_insights(rows, [], TODAY)
        day = next(item for item in result["week"] if item["date"] == tomorrow.isoformat())
        self.assertEqual(day["tasks"], 1)
        self.assertEqual(day["estimated_minutes"], 45)
