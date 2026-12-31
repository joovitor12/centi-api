import json
from datetime import datetime

from app.clock import ZONE
from db.nudges import add_note, open_notes
from tests.conftest import at
from tools.google_account import first_block, free_gaps
from tools.nudges import NudgeTools


def _timed(start: str, end: str, summary: str = "Meet") -> dict:
    return {
        "summary": summary,
        "start": {"dateTime": start},
        "end": {"dateTime": end},
    }


DAY_START = datetime(2026, 12, 12, 0, 0, tzinfo=ZONE)
DAY_END = datetime(2026, 12, 13, 0, 0, tzinfo=ZONE)


def test_an_empty_day_is_one_free_gap():
    assert free_gaps([], DAY_START, DAY_END) == [(DAY_START, DAY_END)]
    assert first_block([], DAY_START, DAY_END, 30) == (
        DAY_START,
        datetime(2026, 12, 12, 0, 30, tzinfo=ZONE),
    )


def test_one_meeting_in_the_middle_leaves_gaps_on_both_sides():
    events = [_timed("2026-12-12T10:00:00", "2026-12-12T11:00:00")]
    meeting_start = datetime(2026, 12, 12, 10, 0, tzinfo=ZONE)
    meeting_end = datetime(2026, 12, 12, 11, 0, tzinfo=ZONE)

    assert free_gaps(events, DAY_START, DAY_END) == [
        (DAY_START, meeting_start),
        (meeting_end, DAY_END),
    ]
    assert first_block(events, DAY_START, DAY_END, 30) == (
        DAY_START,
        datetime(2026, 12, 12, 0, 30, tzinfo=ZONE),
    )


def test_no_gap_left_when_the_day_is_full():
    events = [_timed("2026-12-12T00:00:00", "2026-12-13T00:00:00")]

    assert free_gaps(events, DAY_START, DAY_END) == []
    assert first_block(events, DAY_START, DAY_END, 30) is None


def test_all_day_events_are_not_busy():
    events = [{"summary": "Holiday", "start": {"date": "2026-12-12"}, "end": {"date": "2026-12-13"}}]

    assert free_gaps(events, DAY_START, DAY_END) == [(DAY_START, DAY_END)]


def test_propose_does_not_create_an_event(monkeypatch):
    add_note("n1", "Pay rent", "2026-12-12")
    created = []

    class Calendar:
        def create_event(self, **kwargs):
            created.append(kwargs)
            return json.dumps({"id": "evt"})

    monkeypatch.setattr("tools.nudges.calendar_events", lambda start, end, limit=20: [])
    monkeypatch.setattr("tools.nudges.build_calendar", lambda interactive=False: Calendar())
    monkeypatch.setattr("tools.nudges.datetime", _frozen(at(12, 9, 0)))

    reply = json.loads(NudgeTools().propose_note_block("n1"))

    assert reply["created"] is False
    assert reply["title"] == "Pay rent"
    assert reply["start"] == "2026-12-12T09:00:00-03:00"
    assert reply["end"] == "2026-12-12T09:30:00-03:00"
    assert created == []
    assert [row["id"] for row in open_notes()] == ["n1"]


def test_create_note_block_writes_the_event_and_leaves_the_note_open(monkeypatch):
    add_note("n1", "Pay rent", "2026-12-12")
    created = []

    class Calendar:
        def create_event(self, **kwargs):
            created.append(kwargs)
            return json.dumps({"id": "evt-1"})

    monkeypatch.setattr("tools.nudges.calendar_events", lambda start, end, limit=20: [])
    monkeypatch.setattr("tools.nudges.build_calendar", lambda interactive=False: Calendar())

    reply = json.loads(
        NudgeTools().create_note_block("n1", "2026-12-12T09:00:00", "2026-12-12T09:30:00")
    )

    assert reply["event_id"] == "evt-1"
    assert reply["status"] == "open"
    assert created == [
        {
            "start_date": "2026-12-12T09:00:00",
            "end_date": "2026-12-12T09:30:00",
            "title": "Pay rent",
            "timezone": "America/Sao_Paulo",
        }
    ]
    assert [row["id"] for row in open_notes()] == ["n1"]


def test_propose_says_when_no_gap_is_left(monkeypatch):
    add_note("n1", "Pay rent", "2026-12-12")
    monkeypatch.setattr(
        "tools.nudges.calendar_events",
        lambda start, end, limit=20: [_timed("2026-12-12T09:00:00", "2026-12-13T00:00:00")],
    )
    monkeypatch.setattr("tools.nudges.datetime", _frozen(at(12, 9, 0)))

    reply = json.loads(NudgeTools().propose_note_block("n1"))

    assert reply["error"] == "No free gap left before that day ends."


def _frozen(moment: datetime):
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment if tz is None else moment.astimezone(tz)

    return FrozenDateTime
