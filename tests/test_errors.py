"""A failure in the chat must name the step that broke, in the console and (briefly) to the officer.
No database or model is needed."""
import contextlib
import io
import unittest
from unittest import mock

from backend.chat import stream
from backend.security import CurrentUser
from common import errors

USER = CurrentUser(1, "dept1", "Officer", "department_user", ["D01"])
LOADED = ("conv-1", "title", [], "Bhopal mein kitne cases hain?", 7)


def run_chat() -> tuple[list[str], str]:
    console = io.StringIO()
    with contextlib.redirect_stdout(console):
        events = list(stream.stream_answer(USER, None, "Bhopal mein kitne cases hain?"))
    return events, console.getvalue()


class ChatErrorsNameTheStep(unittest.TestCase):
    def test_router_failure(self):
        with mock.patch.object(stream, "_load_conversation", return_value=LOADED), \
                mock.patch.object(stream.answer, "route", side_effect=AttributeError("no attribute 'understand'")):
            events, console = run_chat()
        self.assertIn("event: error", events[-1])
        self.assertIn("understanding the question", events[-1])
        self.assertNotIn("understand'", events[-1])                  # no internals for the officer
        self.assertIn("[chat] FAILED while understanding the question", console)
        self.assertIn("backend/chat/stream.py", console)             # where to look

    def test_database_failure(self):
        with mock.patch.object(stream, "_load_conversation", side_effect=OSError("connection refused")):
            events, console = run_chat()
        self.assertIn("loading the conversation", events[-1])
        self.assertIn("OSError: connection refused", console)


class ChatStillWorks(unittest.TestCase):
    def test_greeting_streams_and_saves(self):
        greeting = ("conv-1", "title", [], "hello", 7)
        with mock.patch.object(stream, "_load_conversation", return_value=greeting), \
                mock.patch.object(stream, "_save_answer", return_value=9) as save, \
                mock.patch.object(stream.audit, "log"), \
                mock.patch.object(stream.answer.records, "vocab", return_value={}), \
                mock.patch.object(stream.answer.records, "anchor_date", return_value=None):
            events = list(stream.stream_answer(USER, None, "hello"))
        self.assertEqual([e.split("\n")[0] for e in events], ["event: meta", "event: token", "event: done"])
        save.assert_called_once()


class ShortErrorLine(unittest.TestCase):
    def test_names_the_file(self):
        try:
            errors.ROOT and {}["missing"]
        except KeyError as exc:
            self.assertRegex(errors.short(exc), r"^KeyError: 'missing' \(at tests/test_errors.py:\d+ in test_names_the_file\)$")


if __name__ == "__main__":
    unittest.main()
