import json
from pathlib import Path

import pytest

import app.meeting_notes
from app.delivery import deliver
from app.meeting_notes import notes_nudges
from db.nudges import open_notes
from tests.conftest import at
from tools.memory import MEMORY_INSTRUCTIONS
from tools.nudges import INSTRUCTIONS, NudgeTools

CENTI = (Path(__file__).resolve().parents[1] / "agents" / "centi.py").read_text()


def _event(**overrides):
    event = {
        "id": "e1",
        "summary": "Design review",
        "start": {"dateTime": "2026-12-12T10:00:00-03:00"},
        "end": {"dateTime": "2026-12-12T11:00:00-03:00"},
    }
    event.update(overrides)
    return event


@pytest.fixture
def calendar(monkeypatch):
    events = [_event()]

    def calendar_events(start, end, limit):
        return list(events)

    monkeypatch.setattr(app.meeting_notes, "_window", None)
    monkeypatch.setattr(app.meeting_notes, "calendar_events", calendar_events)
    return events


def test_notes_go_out_once_after_the_event_ends(sender, calendar):
    deliver([notes_nudges], at(12, 10, 59), sender)
    assert sender.texts == []

    deliver([notes_nudges], at(12, 11, 0), sender)
    deliver([notes_nudges], at(12, 11, 1), sender)

    assert sender.texts == ["Design review ended. What was agreed?"]


def test_an_event_that_ended_earlier_today_still_gets_one_nudge(sender, calendar):
    deliver([notes_nudges], at(12, 18, 0), sender)
    deliver([notes_nudges], at(12, 18, 1), sender)

    assert sender.texts == ["Design review ended. What was agreed?"]


def test_an_undelivered_notes_nudge_is_dropped_after_midnight(sender, calendar):
    sender.failures = 1
    deliver([notes_nudges], at(12, 23, 50), sender)
    deliver([notes_nudges], at(13, 0, 0), sender)

    assert sender.texts == []


def test_an_event_that_ended_yesterday_is_not_asked_about(sender, calendar):
    deliver([notes_nudges], at(13, 8, 0), sender)

    assert sender.texts == []


@pytest.mark.parametrize(
    "event",
    [
        _event(status="cancelled"),
        _event(attendees=[{"self": True, "responseStatus": "declined"}]),
        _event(eventType="outOfOffice"),
        _event(eventType="focusTime"),
        _event(eventType="workingLocation"),
        _event(eventType="birthday"),
        _event(start={"date": "2026-12-12"}, end={"date": "2026-12-13"}),
    ],
)
def test_skip_rules_match_meeting_prep(sender, calendar, event):
    calendar[:] = [event]
    deliver([notes_nudges], at(12, 18, 0), sender)

    assert sender.texts == []


def test_a_user_reply_becomes_notes_through_the_existing_note_path():
    saved = json.loads(NudgeTools().note("Send Ana the deck"))

    assert saved["text"] == "Send Ana the deck"
    assert saved["status"] == "open"
    notes = open_notes()
    assert len(notes) == 1
    assert notes[0]["id"] == saved["id"]
    assert notes[0]["text"] == "Send Ana the deck"


def test_the_agent_is_told_to_save_agreements_as_notes_not_invented_memory():
    assert "what was agreed" in CENTI
    assert "save each action as a loose note" in CENTI
    assert "Do not invent agreements the user did not state." in CENTI
    assert "call note once per action" in INSTRUCTIONS
    assert "Do not store tasks; those belong in notes." in MEMORY_INSTRUCTIONS
