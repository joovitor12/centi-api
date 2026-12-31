from datetime import datetime, timedelta
from typing import Any, Optional

from app.delivery import Due, Message
from app.tracing import observation
from tools.google_account import calendar_events, event_time
from tools.memory import search_facts

from agno.utils.log import log_error

LEAD = timedelta(minutes=15)
REFRESH = timedelta(minutes=5)
SKIP_TYPES = {"outOfOffice", "focusTime", "workingLocation", "birthday"}

_window: Optional[tuple[datetime, datetime, list[dict[str, Any]]]] = None


def _declined(event: dict[str, Any]) -> bool:
    for person in event.get("attendees") or []:
        if person.get("self") and person.get("responseStatus") == "declined":
            return True
    return False


def event_key(event: dict[str, Any]) -> str:
    start = (event.get("start") or {}).get("dateTime") or ""
    return f"{event.get('id') or event.get('summary')}|{start}"


def skip_event(event: dict[str, Any]) -> bool:
    if event.get("status") == "cancelled" or _declined(event):
        return True
    return event.get("eventType") in SKIP_TYPES


def is_due(event: dict[str, Any], now: datetime) -> bool:
    if skip_event(event):
        return False
    start = event_time(event)
    if start is None:
        return False
    return now < start <= now + LEAD


def meet_link(event: dict[str, Any]) -> str:
    link = str(event.get("hangoutLink") or "").strip()
    if link:
        return link
    for entry in (event.get("conferenceData") or {}).get("entryPoints") or []:
        if entry.get("entryPointType") == "video" and entry.get("uri"):
            return str(entry["uri"]).strip()
    return ""


def _people(event: dict[str, Any]) -> str:
    names: list[str] = []
    for person in event.get("attendees") or []:
        if person.get("self") or person.get("resource") or person.get("responseStatus") == "declined":
            continue
        name = str(person.get("displayName") or person.get("email") or "").strip()
        if name:
            names.append(name)
    return ", ".join(names[:5])


def memory_query(event: dict[str, Any]) -> str:
    parts = [str(event.get("summary") or "").strip(), _people(event)]
    return " ".join(part for part in parts if part)


def compose_prep(event: dict[str, Any], memories: list[str]) -> str:
    start = event_time(event)
    clock = start.strftime("%H:%M") if start else ""
    title = event.get("summary") or "(no title)"
    lines = [f"Coming up at {clock} — {title}"]
    people = _people(event)
    if people:
        lines.append(f"With {people}")
    link = meet_link(event)
    if link:
        lines.append(link)
    location = str(event.get("location") or "").strip()
    if location and location != link:
        lines.append(location)
    facts = [" ".join(fact.split()) for fact in memories if fact and fact.strip()]
    if facts:
        lines.append("")
        lines.append("About this:")
        lines.extend(f"• {fact}" for fact in facts[:3])
    return "\n".join(lines)


def _events_soon(now: datetime) -> list[dict[str, Any]]:
    """Events starting soon. The calendar is read for a window a little past LEAD and reused for REFRESH,
    so a new or moved event can take up to REFRESH to be noticed."""
    global _window
    if _window is not None:
        fetched_at, until, events = _window
        if fetched_at <= now < fetched_at + REFRESH and now + LEAD <= until:
            return events
    until = now + LEAD + REFRESH
    _window = (now, until, calendar_events(now, until, limit=25))
    return _window[2]


def _facts(event: dict[str, Any]) -> list[str]:
    query = memory_query(event)
    if not query:
        return []
    with observation("recall-meeting-facts", as_type="retriever", input={"query": query}) as step:
        try:
            facts = search_facts(query)
        except Exception as error:
            log_error(f"Meeting prep memory lookup failed: {error}")
            facts = []
        step.update(output=facts)
    return facts


def _write_prep(event: dict[str, Any]) -> Message:
    start = event_time(event)
    with observation(
        "prepare-meeting",
        as_type="chain",
        input={"title": event.get("summary") or "(no title)", "start": start.isoformat() if start else None, "with": _people(event)},
        metadata={"nudge": "meeting-prep"},
        tags=["nudge"],
    ) as trace:
        text = compose_prep(event, _facts(event))
        trace.update(output=text)
    return Message(text)


def prep_nudges(now: datetime) -> list[Due]:
    return [
        Due(
            key=f"prep:{event_key(event)}",
            compose=lambda event=event: _write_prep(event),
            expires_at=event_time(event),
        )
        for event in _events_soon(now)
        if is_due(event, now)
    ]
