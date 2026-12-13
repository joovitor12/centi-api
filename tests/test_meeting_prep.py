from datetime import timedelta

import pytest

import app.meeting_prep
from app.delivery import deliver
from app.meeting_prep import prep_nudges
from tests.conftest import at


@pytest.fixture
def calendar(monkeypatch):
    calls = []
    events = [
        {
            "id": "e1",
            "summary": "Design review",
            "start": {"dateTime": "2026-12-12T10:00:00-03:00"},
            "attendees": [{"email": "ana@example.com"}],
        }
    ]

    def calendar_events(start, end, limit):
        calls.append((start, end))
        return [event for event in events if start.isoformat() <= event["start"]["dateTime"] < end.isoformat()]

    monkeypatch.setattr(app.meeting_prep, "_window", None)
    monkeypatch.setattr(app.meeting_prep, "calendar_events", calendar_events)
    monkeypatch.setattr(app.meeting_prep, "search_facts", lambda query: ["Ana prefers short decks"])
    return calls


def test_the_calendar_is_read_once_per_refresh_not_every_tick(sender, calendar):
    for second in range(0, 300, 20):
        deliver([prep_nudges], at(12, 9, 40) + timedelta(seconds=second), sender)
    assert len(calendar) == 1

    deliver([prep_nudges], at(12, 9, 45), sender)
    assert len(calendar) == 2


def test_a_prep_goes_out_once_inside_the_lead_time(sender, calendar):
    deliver([prep_nudges], at(12, 9, 40), sender)
    assert sender.texts == []

    deliver([prep_nudges], at(12, 9, 45), sender)
    deliver([prep_nudges], at(12, 9, 46), sender)

    assert len(sender.texts) == 1
    assert sender.texts[0].startswith("Coming up at 10:00 — Design review")
    assert "• Ana prefers short decks" in sender.texts[0]
