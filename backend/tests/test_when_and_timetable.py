"""Date parsing for assistant commands, and cleaning of timetable items the model returned."""
import unittest
from datetime import date, timedelta

from app.planner import extract_when, handle_message
from app.services.timetable import clean_item

TODAY = date(2026, 3, 10)  # a Tuesday


class ExtractWhenTests(unittest.TestCase):
    def test_an_iso_date_and_a_time_range_are_pulled_out(self):
        info, leftover = extract_when("Statistics 2026-03-12 9-11", TODAY)
        self.assertEqual(info["date"], date(2026, 3, 12))
        self.assertEqual(info["start"], "09:00")
        self.assertEqual(info["end"], "11:00")
        self.assertIn("Statistics", leftover)

    def test_tomorrow_and_a_duration_are_read(self):
        info, leftover = extract_when("Read chapter 5 due tomorrow 40m", TODAY)
        self.assertEqual(info["date"], TODAY + timedelta(days=1))
        self.assertEqual(info["minutes"], 40)
        self.assertIn("Read chapter 5", leftover)

    def test_weekday_names_become_the_next_matching_day(self):
        info, leftover = extract_when("Lab Friday 14:00", TODAY)
        self.assertEqual(info["weekdays"], [4])
        self.assertEqual(info["date"], date(2026, 3, 13))
        self.assertIn("Lab", leftover)

    def test_an_afternoon_hour_without_am_or_pm_is_treated_as_pm(self):
        info, _ = extract_when("class 2-4", TODAY)
        self.assertEqual(info["start"], "14:00")
        self.assertEqual(info["end"], "16:00")


class CleanItemTests(unittest.TestCase):
    def test_a_weekly_class_is_kept(self):
        item = clean_item({"kind": "class", "title": "STAT 201", "subject": "Statistics",
                           "weekday": 0, "start_time": "09:00", "end_time": "11:00", "location": "B2"}, TODAY)
        self.assertEqual(item["weekday"], 0)
        self.assertEqual(item["end_time"], "11:00")

    def test_a_bad_time_or_missing_weekday_is_dropped(self):
        self.assertIsNone(clean_item({"kind": "class", "title": "Bad", "weekday": 1, "start_time": "9am"}, TODAY))
        self.assertIsNone(clean_item({"kind": "class", "title": "No day", "start_time": "10:00"}, TODAY))

    def test_a_past_test_is_dropped_and_an_end_before_the_start_is_cleared(self):
        self.assertIsNone(clean_item({"kind": "test", "title": "Old exam", "date": "2020-01-01", "start_time": "14:00"}, TODAY))
        item = clean_item({"kind": "test", "title": "Statistics exam", "date": "2026-03-20",
                           "start_time": "14:00", "end_time": "13:00"}, TODAY)
        self.assertIsNone(item["end_time"])
        self.assertEqual(item["date"], "2026-03-20")


class HandleMessageSmokeTests(unittest.TestCase):
    def test_help_lists_the_commands_the_parser_always_understands(self):
        class Empty:
            def execute(self, sql, params=()):
                return self

            def fetchall(self):
                return []

        result = handle_message(Empty(), "help", TODAY, "2026-03-10T00:00:00")
        self.assertFalse(result["changed"])
        self.assertIn("class Statistics", result["reply"])
