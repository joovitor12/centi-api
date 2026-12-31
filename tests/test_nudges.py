import json
from datetime import date, datetime, timedelta

import pytest

import app.briefing
import app.meeting_notes
import app.meeting_prep
from app.delivery import deliver
from app.nudge_loop import JOBS
from app.clock import ZONE
from db.nudges import add_note, add_reminder, notes_to_chase, open_notes, pending_reminders
from tests.conftest import at
from tools.nudges import NudgeTools


@pytest.fixture(autouse=True)
def no_calendar(monkeypatch):
    monkeypatch.setattr(app.briefing, "_calendar_lines", lambda now, day=None: ["• Nothing scheduled."])
    monkeypatch.setattr(app.meeting_prep, "_events_soon", lambda now: [])
    monkeypatch.setattr(app.meeting_notes, "_events_today", lambda now: [])


def test_briefing_lists_due_notes_and_chase_covers_only_later_ones(sender):
    add_note("a", "Pay rent", "2026-12-12")
    add_note("b", "Read book")

    deliver(JOBS, at(12, 7, 59), sender)
    assert sender.texts == []

    deliver(JOBS, at(12, 8, 0), sender)
    assert len(sender.texts) == 1
    briefing = sender.texts[0]
    assert "*Due*\n• Pay rent" in briefing
    assert "*Open*\n• Read book" in briefing

    add_note("c", "Call bank", "2026-12-12")
    deliver(JOBS, at(12, 10, 0), sender)
    deliver(JOBS, at(12, 10, 1), sender)
    assert sender.texts[1:] == ["Due:\n• Call bank"]

    deliver(JOBS, at(13, 8, 0), sender)
    assert "*Due*\n• Pay rent (since 12 Dec)\n• Call bank (since 12 Dec)" in sender.texts[-1]


def test_a_reminder_is_sent_once_and_leaves_the_pending_list(sender):
    add_reminder("r1", "Stretch", at(12, 9, 0))

    deliver(JOBS, at(12, 7, 0), sender)
    deliver(JOBS, at(12, 9, 0), sender)
    deliver(JOBS, at(12, 9, 1), sender)

    assert [text for text in sender.texts if text.startswith("Reminder")] == ["Reminder: Stretch"]
    assert pending_reminders() == []


def test_a_broken_briefing_does_not_block_reminders(sender, monkeypatch):
    def broken(now):
        raise RuntimeError("calendar exploded")

    monkeypatch.setattr(app.briefing, "_calendar_lines", broken)
    add_reminder("r1", "Stretch", at(12, 8, 0))

    deliver(JOBS, at(12, 8, 0), sender)

    assert sender.texts == ["Reminder: Stretch"]


def test_evening_summary_waits_until_evening_time_and_lists_notes(sender, monkeypatch):
    add_note("a", "Pay rent", "2026-12-12")
    add_note("b", "Call bank", "2026-12-13")
    add_note("c", "Read book")
    seen = []

    def calendar_lines(now, day=None):
        seen.append(day)
        return ["• Standup"]

    deliver(JOBS, at(12, 8, 0), sender)
    monkeypatch.setattr(app.briefing, "_calendar_lines", calendar_lines)

    deliver(JOBS, at(12, 17, 59), sender)
    assert not any(text.startswith("Evening") for text in sender.texts)

    deliver(JOBS, at(12, 18, 0), sender)
    evening = next(text for text in sender.texts if text.startswith("Evening"))
    assert "*Due today*\n• 1. Pay rent" in evening
    assert "*Due tomorrow*\n• 2. Call bank" in evening
    assert "*Open*\n• 3. Read book" in evening
    assert "*Tomorrow*\n• Standup" in evening
    assert "Reply done 1" in evening
    assert "postpone 1" in evening
    assert seen == [date(2026, 12, 13)]

    deliver(JOBS, at(12, 18, 1), sender)
    assert sum(text.startswith("Evening") for text in sender.texts) == 1


def test_finish_and_postpone_from_the_evening_list_number():
    add_note("a", "Pay rent", "2026-12-12")
    add_note("b", "Read book")
    tools = NudgeTools()

    finished = json.loads(tools.finish_note("2"))
    assert finished["text"] == "Read book"

    later = (datetime.now(ZONE).date() + timedelta(days=3)).isoformat()
    postponed = json.loads(tools.postpone_note("1", later))
    assert postponed["due_on"] == later
    assert [note["id"] for note in open_notes()] == ["a"]
    assert notes_to_chase(date(2026, 12, 12)) == []
    assert [note["id"] for note in notes_to_chase(date.fromisoformat(later))] == ["a"]

    defaulted = json.loads(tools.postpone_note("1"))
    tomorrow = (datetime.now(ZONE).date() + timedelta(days=1)).isoformat()
    assert defaulted["due_on"] == tomorrow
    assert [note["id"] for note in notes_to_chase(datetime.now(ZONE).date())] == []
    assert [note["id"] for note in notes_to_chase(date.fromisoformat(tomorrow))] == ["a"]
