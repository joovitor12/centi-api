import pytest

import app.briefing
import app.meeting_prep
from app.delivery import deliver
from app.nudge_loop import JOBS
from db.nudges import add_note, add_reminder, pending_reminders
from tests.conftest import at


@pytest.fixture(autouse=True)
def no_calendar(monkeypatch):
    monkeypatch.setattr(app.briefing, "_calendar_lines", lambda now: ["• Nothing scheduled."])
    monkeypatch.setattr(app.meeting_prep, "_events_soon", lambda now: [])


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
