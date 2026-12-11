import json
from datetime import datetime, timedelta
from typing import Any, Optional

from app.slack_dm import post_dm
from db.nudges import ZONE, mark_prep_sent, prep_already_sent
from tools.calendar import open_calendar
from tools.memory import search_facts

from agno.utils.log import log_error

LEAD = timedelta(minutes=15)
SKIP_TYPES = {"outOfOffice", "focusTime", "workingLocation", "birthday"}


def _start(event: dict[str, Any]) -> Optional[datetime]:
    raw = (event.get("start") or {}).get("dateTime")
    if not raw:
        return None
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZONE)
    return parsed.astimezone(ZONE)


def _declined(event: dict[str, Any]) -> bool:
    for person in event.get("attendees") or []:
        if person.get("self") and person.get("responseStatus") == "declined":
            return True
    return False


def event_key(event: dict[str, Any]) -> str:
    start = (event.get("start") or {}).get("dateTime") or ""
    return f"{event.get('id') or event.get('summary')}|{start}"


def is_due(event: dict[str, Any], now: datetime) -> bool:
    if event.get("status") == "cancelled" or _declined(event):
        return False
    if event.get("eventType") in SKIP_TYPES:
        return False
    start = _start(event)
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
    start = _start(event)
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
    calendar = open_calendar()
    end = now + LEAD
    raw = calendar.list_events(limit=10, start_date=now.isoformat(), end_date=end.isoformat())
    payload = json.loads(raw)
    if payload.get("error"):
        raise RuntimeError(payload["error"])
    events = payload.get("events") or []
    return [event for event in events if isinstance(event, dict)]


def _facts(event: dict[str, Any]) -> list[str]:
    query = memory_query(event)
    if not query:
        return []
    try:
        return search_facts(query)
    except Exception as error:
        log_error(f"Meeting prep memory lookup failed: {error}")
        return []


def deliver_preps(now: datetime) -> None:
    try:
        events = _events_soon(now)
    except Exception as error:
        log_error(f"Meeting prep calendar lookup failed: {error}")
        return
    for event in events:
        if not is_due(event, now):
            continue
        key = event_key(event)
        if prep_already_sent(key):
            continue
        try:
            post_dm(compose_prep(event, _facts(event)))
        except Exception as error:
            log_error(f"Failed to send meeting prep {key}: {error}")
            continue
        mark_prep_sent(key)
