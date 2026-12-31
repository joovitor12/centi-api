from datetime import datetime, timedelta
from typing import Any, Optional

from app.clock import next_midnight
from app.delivery import Due, Message
from app.llm import complete
from app.meeting_prep import _people, event_key, skip_event
from tools.google_account import calendar_events, event_time

from agno.utils.log import log_error

REFRESH = timedelta(minutes=5)
# shortcut: a day with more than 50 events can miss a Meeting notes Nudge, raise the limit when that happens.
FALLBACK_QUESTION = "How did it go?"

_window: Optional[tuple[datetime, datetime, list[dict[str, Any]]]] = None


def is_due(event: dict[str, Any], now: datetime) -> bool:
    if skip_event(event):
        return False
    end = event_time(event, "end")
    if end is None or end.date() != now.date():
        return False
    return end <= now


def _details(event: dict[str, Any]) -> str:
    title = event.get("summary") or "(no title)"
    lines = [f"Title: {title}"]
    description = " ".join(str(event.get("description") or "").split())
    if description:
        lines.append(f"Description: {description[:500]}")
    people = _people(event)
    if people:
        lines.append(f"Attendees: {people}")
    return "\n".join(lines)


def _prompt(event: dict[str, Any]) -> str:
    return (
        "A calendar event just ended. Ask the user one short question about it, in English. "
        "Read the event and pick a question that fits. A work meeting can ask what was agreed. "
        "A practice, appointment, or personal event should ask something that fits, such as how it went. "
        "Do not invent details. Reply with the question only.\n\n"
        f"{_details(event)}"
    )


def _question(event: dict[str, Any]) -> str:
    try:
        raw = complete(_prompt(event), max_tokens=80)
    except Exception as error:
        log_error(f"Meeting notes question failed: {error}")
        return FALLBACK_QUESTION
    text = (raw or "").strip()
    line = text.splitlines()[0].strip().strip("\"'") if text else ""
    return line or FALLBACK_QUESTION


def compose_notes(event: dict[str, Any]) -> str:
    title = event.get("summary") or "(no title)"
    return f"{title} ended. {_question(event)}"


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
