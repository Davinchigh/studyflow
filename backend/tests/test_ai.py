"""The Gemini-backed assistant and timetable photo reader, with Google's answers faked."""
import io
import json
import os
import unittest
import urllib.error
import uuid
from datetime import date, timedelta
from unittest import mock

from test_routes_and_planner import call  # noqa: E402  (sets up the temporary database first)

from app import ai, config, middleware, workspaces  # noqa: E402

TODAY = date.today()
KEY = {"GEMINI_API_KEY": "test-key"}


def gemini_answer(payload):
    """What Google sends back: the JSON we asked for, as the text of the first candidate."""
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]}


@unittest.skipIf(config.DATABASE_URL, "route tests use the local SQLite mode")
class AssistantWithAiTests(unittest.TestCase):
    def setUp(self):
        self.workspace = uuid.uuid4().hex
        middleware._hits.clear()
        with workspaces._accounts() as db:
            db.execute("DELETE FROM ai_usage")
        call("POST", "/api/plan/clear", self.workspace)

    def say(self, message):
        return call("POST", "/api/assistant", self.workspace, {"message": message})[1]

    def test_a_free_text_message_becomes_commands_that_change_the_plan(self):
        friday = TODAY + timedelta(days=4)
        answer = {"commands": [f"task Economics essay for Economics due {friday.isoformat()} 120m",
                               f"test Statistics on {friday.isoformat()} 14:00"],
                  "reply": "Good luck this week."}
        with mock.patch.dict(os.environ, KEY), mock.patch.object(ai, "_post", return_value=gemini_answer(answer)) as post:
            result = self.say("ugh I have an econ essay and a stats exam on friday at 2")
        self.assertTrue(result["changed"])
        self.assertTrue(result["undoable"])
        self.assertIn("Good luck this week.", result["reply"])
        self.assertIn("Economics essay", result["reply"])
        self.assertIn("Statistics test", result["reply"])
        # Google is told today's date so it can work out "friday".
        sent = post.call_args[0][1]
        self.assertIn(TODAY.isoformat(), sent["contents"][0]["parts"][0]["text"])
        titles = [task["title"] for task in call("GET", "/api/tasks", self.workspace)[1]]
        self.assertIn("Economics essay", titles)
        # One undo reverses everything that message did.
        self.say("undo")
        titles = [task["title"] for task in call("GET", "/api/tasks", self.workspace)[1]]
        self.assertNotIn("Economics essay", titles)
        self.assertEqual(call("GET", "/api/events", self.workspace)[1], [])

    def test_a_plain_question_gets_a_reply_and_changes_nothing(self):
        answer = {"commands": [], "reply": "Try 25-minute blocks with short breaks."}
        with mock.patch.dict(os.environ, KEY), mock.patch.object(ai, "_post", return_value=gemini_answer(answer)):
            result = self.say("how do I stop procrastinating")
        self.assertFalse(result["changed"])
        self.assertEqual(result["reply"], "Try 25-minute blocks with short breaks.")

    def test_exact_commands_skip_the_ai(self):
        with mock.patch.dict(os.environ, KEY), mock.patch.object(ai, "_post") as post:
            result = self.say("task Read chapter 5 for Statistics due tomorrow 40m")
        post.assert_not_called()
        self.assertTrue(result["changed"])

    def test_without_a_key_the_command_parser_answers(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}), mock.patch.object(ai, "_post") as post:
            result = self.say("I have a Statistics exam on Friday")
        post.assert_not_called()
        self.assertTrue(result["changed"])

    def test_when_every_model_is_out_of_quota_the_parser_takes_over(self):
        busy = urllib.error.HTTPError("url", 429, "quota", {}, io.BytesIO(b"{}"))
        with mock.patch.dict(os.environ, KEY), mock.patch.object(ai, "_post", side_effect=busy) as post:
            result = self.say("I have a Statistics exam on Friday")
        self.assertEqual(post.call_count, len(ai.MODELS))  # the backup model was tried too
        self.assertTrue(result["changed"])
        self.assertIn("Statistics exam", result["reply"])

    def test_the_daily_allowance_stops_ai_use(self):
        answer = {"commands": [], "reply": "Hello!"}
        with mock.patch.dict(os.environ, KEY), mock.patch.object(config, "AI_MESSAGES_PER_DAY", 2), \
                mock.patch.object(ai, "_post", return_value=gemini_answer(answer)) as post:
            self.say("hi there")
            self.say("hi again")
            result = self.say("are you still there")
        self.assertEqual(post.call_count, 2)
        self.assertIn("free AI messages", result["reply"])


@unittest.skipIf(config.DATABASE_URL, "route tests use the local SQLite mode")
class TimetablePhotoTests(unittest.TestCase):
    def setUp(self):
        self.workspace = uuid.uuid4().hex
        middleware._hits.clear()
        with workspaces._accounts() as db:
            db.execute("DELETE FROM ai_usage")
        call("POST", "/api/plan/clear", self.workspace)
        self.photo = {"image": "A" * 200, "mime": "image/jpeg"}

    def test_a_photo_is_read_checked_and_nothing_is_saved_until_confirmed(self):
        exam_day = (TODAY + timedelta(days=10)).isoformat()
        answer = {"items": [
            {"kind": "class", "title": "STAT 201 Statistics", "subject": "Statistics", "weekday": 0, "start_time": "09:00", "end_time": "11:00", "location": "B2"},
            {"kind": "class", "title": "Bad time", "subject": "X", "weekday": 1, "start_time": "9am"},
            {"kind": "class", "title": "No day", "subject": "X", "start_time": "10:00"},
            {"kind": "test", "title": "Statistics exam", "subject": "Statistics", "date": exam_day, "start_time": "14:00", "end_time": "13:00"},
            {"kind": "test", "title": "Old exam", "subject": "Statistics", "date": "2020-01-01", "start_time": "14:00"},
        ], "note": ""}
        with mock.patch.dict(os.environ, KEY), mock.patch.object(ai, "_post", return_value=gemini_answer(answer)) as post:
            status, result = call("POST", "/api/timetable/photo", self.workspace, self.photo)
        self.assertEqual(status, 200)
        self.assertEqual([item["title"] for item in result["items"]], ["STAT 201 Statistics", "Statistics exam"])
        self.assertIsNone(result["items"][1]["end_time"])  # an end before the start is dropped
        self.assertEqual(post.call_args[0][1]["contents"][0]["parts"][0]["inline_data"]["mime_type"], "image/jpeg")
        self.assertEqual(call("GET", "/api/events", self.workspace)[1], [])

        status, counts = call("POST", "/api/events/batch", self.workspace, {"items": result["items"]})
        self.assertEqual(status, 201)
        self.assertEqual((counts["class"], counts["test"]), (1, 1))
        self.assertGreater(counts["study_sessions"], 0)
        # Confirming the same list twice adds nothing new.
        status, again = call("POST", "/api/events/batch", self.workspace, {"items": result["items"]})
        self.assertEqual(again["skipped"], 2)

    def test_a_pdf_goes_to_gemini_as_a_file_and_a_text_file_as_text(self):
        import base64
        answer = {"items": [{"kind": "class", "title": "Biology", "subject": "Biology", "weekday": 3, "start_time": "08:00", "end_time": "10:00"}], "note": ""}
        with mock.patch.dict(os.environ, KEY), mock.patch.object(ai, "_post", return_value=gemini_answer(answer)) as post:
            status, result = call("POST", "/api/timetable/photo", self.workspace, {"image": "JVBERi0xLjQK" * 20, "mime": "application/pdf"})
            self.assertEqual(status, 200)
            self.assertEqual(post.call_args[0][1]["contents"][0]["parts"][0]["inline_data"]["mime_type"], "application/pdf")
            csv = base64.b64encode(b"Day,Time,Course\nThursday,8:00-10:00,Biology\n").decode()
            status, result = call("POST", "/api/timetable/photo", self.workspace, {"image": csv, "mime": "text/csv"})
            self.assertEqual(status, 200)
            self.assertIn("Thursday,8:00-10:00,Biology", post.call_args[0][1]["contents"][0]["parts"][0]["text"])
        self.assertEqual(result["items"][0]["title"], "Biology")
        # Other kinds of file are refused before anything is sent.
        status, _ = call("POST", "/api/timetable/photo", self.workspace, {"image": "A" * 200, "mime": "application/zip"})
        self.assertEqual(status, 422)

    def test_photos_have_their_own_daily_limit(self):
        answer = {"items": [], "note": "This is not a timetable."}
        with mock.patch.dict(os.environ, KEY), mock.patch.object(config, "AI_PHOTOS_PER_DAY", 1), \
                mock.patch.object(ai, "_post", return_value=gemini_answer(answer)):
            first = call("POST", "/api/timetable/photo", self.workspace, self.photo)
            second = call("POST", "/api/timetable/photo", self.workspace, self.photo)
        self.assertEqual(first[0], 200)
        self.assertEqual(first[1]["note"], "This is not a timetable.")
        self.assertEqual(second[0], 429)

    def test_without_a_key_photo_reading_says_it_is_off(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            status, result = call("POST", "/api/timetable/photo", self.workspace, self.photo)
        self.assertEqual(status, 503)


if __name__ == "__main__":
    unittest.main()
