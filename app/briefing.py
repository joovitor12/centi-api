import json
from datetime import date, datetime, timedelta
from typing import Any

from db.nudges import ZONE, open_notes, pending_reminders
from tools.calendar import open_calendar

from agno.utils.log import log_error


def _clock(value: str) -> str:
    parsed = datetime.fromisoformat(value).astimezone(ZONE)
    return parsed.strftime("%H:%M")


def _event_line(event: dict[str, Any]) -> str:
    if event.get("status") == "cancelled":
        return ""
    title = event.get("summary") or "(no title)"
    start = event.get("start") or {}
    end = event.get("end") or {}
    if start.get("dateTime"):
        span = _clock(start["dateTime"])
        if end.get("dateTime"):
            span = f"{span}–{_clock(end['dateTime'])}"
    else:
        span = "All day"
    location = event.get("location")
    line = f"• {span} {title}"
    if location:
        line = f"{line} ({location})"
    return line


def _calendar_lines(now: datetime) -> list[str]:
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    try:
        calendar = open_calendar()
        raw = calendar.list_events(limit=20, start_date=start.isoformat(), end_date=end.isoformat())
        payload = json.loads(raw)
    except Exception as error:
        log_error(f"Briefing calendar lookup failed: {error}")
        return ["• Could not read the calendar."]
    if payload.get("error"):
        log_error(f"Briefing calendar lookup failed: {payload['error']}")
        return ["• Could not read the calendar."]
    lines = [line for line in (_event_line(event) for event in payload.get("events") or []) if line]
    return lines or ["• Nothing scheduled."]


def _reminder_lines(now: datetime) -> list[str]:
    today = now.date()
    lines = []
    for row in pending_reminders():
        due = datetime.fromisoformat(row["due_at"]).astimezone(ZONE)
        if due.date() == today and due >= now:
            lines.append(f"• {due.strftime('%H:%M')} {row['message']}")
    return lines or ["• None waiting."]


def _due_label(due_on: str, today: date) -> str:
    due = date.fromisoformat(due_on)
    when = f"{due.day} {due.strftime('%b')}"
    if due == today:
        return " (due today)"
    if due < today:
        return f" (due {when}, still open)"
    return f" (due {when})"


def _note_lines(now: datetime) -> list[str]:
    rows = open_notes()
    if not rows:
        return ["• Nothing open."]
    today = now.date()
    shown = rows[:20]
    lines = [f"• {row['text']}{_due_label(row['due_on'], today) if row.get('due_on') else ''}" for row in shown]
    extra = len(rows) - len(shown)
    if extra:
        lines.append(f"• …and {extra} more.")
    return lines


def compose_briefing(now: datetime) -> str:
    day = now.strftime("%A, %d %b")
    calendar = "\n".join(_calendar_lines(now))
    reminders = "\n".join(_reminder_lines(now))
    notes = "\n".join(_note_lines(now))
    return f"Today, {day}\n\n*Calendar*\n{calendar}\n\n*Reminders*\n{reminders}\n\n*Open*\n{notes}"
