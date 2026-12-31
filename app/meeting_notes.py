from datetime import datetime, timedelta
from typing import Any, Optional

from app.clock import next_midnight
from app.delivery import Due, Message
from app.meeting_prep import event_key, skip_event
from tools.google_account import calendar_events, event_time

REFRESH = timedelta(minutes=5)
# shortcut: a day with more than 50 events can miss a Meeting notes Nudge, raise the limit when that happens.

_window: Optional[tuple[datetime, datetime, list[dict[str, Any]]]] = None


def is_due(event: dict[str, Any], now: datetime) -> bool:
    if skip_event(event):
        return False
    end = event_time(event, "end")
    if end is None or end.date() != now.date():
        return False
    return end <= now


def compose_notes(event: dict[str, Any]) -> str:
    title = event.get("summary") or "(no title)"
    return f"{title} ended. What was agreed?"


def _events_today(now: datetime) -> list[dict[str, Any]]:
    """Today's events. The calendar is reused for REFRESH, so a new or moved event can take up to REFRESH to be noticed."""
    global _window
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    until = start + timedelta(days=1)
    if _window is not None:
        fetched_at, cached_until, events = _window
        if fetched_at <= now < fetched_at + REFRESH and cached_until == until:
            return events
    _window = (now, until, calendar_events(start, until, limit=50))
    return _window[2]


def notes_nudges(now: datetime) -> list[Due]:
    return [
        Due(
            key=f"notes:{event_key(event)}",
            compose=lambda event=event: Message(compose_notes(event)),
            expires_at=next_midnight(now),
        )
        for event in _events_today(now)
        if is_due(event, now)
    ]
