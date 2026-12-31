from datetime import date, datetime, timedelta
from typing import Any

from app.clock import ZONE, at_clock, day_label, next_midnight
from app.delivery import Due, Message
from db.nudges import mark_chased, open_notes, pending_reminders
from tools.google_account import GoogleError, calendar_events, event_time
from tools.nudges import briefing_at

from agno.utils.log import log_error


def briefing_key(day: date) -> str:
    return f"briefing:{day.isoformat()}"


def _event_line(event: dict[str, Any]) -> str:
    if event.get("status") == "cancelled":
        return ""
    title = event.get("summary") or "(no title)"
    start, end = event_time(event, "start"), event_time(event, "end")
    if start:
        span = f"{start:%H:%M}–{end:%H:%M}" if end else f"{start:%H:%M}"
    else:
        span = "All day"
    location = event.get("location")
    line = f"• {span} {title}"
    if location:
        line = f"{line} ({location})"
    return line


def _calendar_lines(now: datetime, day: date | None = None) -> list[str]:
    target = day or now.date()
    start = datetime(target.year, target.month, target.day, tzinfo=now.tzinfo)
    end = start + timedelta(days=1)
    try:
        events = calendar_events(start, end)
    except GoogleError as error:
        log_error(f"Calendar: {error}")
        return ["• Could not read the calendar."]
    lines = [line for line in (_event_line(event) for event in events) if line]
    return lines or ["• Nothing scheduled."]


def _reminder_lines(now: datetime) -> list[str]:
    today = now.date()
    lines = []
    for row in pending_reminders():
        due = datetime.fromisoformat(row["due_at"]).astimezone(ZONE)
        if due.date() == today and due >= now:
            lines.append(f"• {due.strftime('%H:%M')} {row['message']}")
    return lines or ["• None waiting."]


def note_line(row: dict[str, Any], today: date) -> str:
    """A Note as a bullet: overdue Notes say since when, future ones say when."""
    if not row.get("due_on"):
        return f"• {row['text']}"
    due = date.fromisoformat(row["due_on"])
    if due < today:
        return f"• {row['text']} (since {day_label(due)})"
    if due > today:
        return f"• {row['text']} (due {day_label(due)})"
    return f"• {row['text']}"


def due_notes(rows: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    return [row for row in rows if row.get("due_on") and date.fromisoformat(row["due_on"]) <= today]


def _open_lines(rows: list[dict[str, Any]], today: date, any_due: bool) -> list[str]:
    if not rows:
        return ["• Nothing else open."] if any_due else ["• Nothing open."]
    shown = rows[:20]
    lines = [note_line(row, today) for row in shown]
    extra = len(rows) - len(shown)
    if extra:
        lines.append(f"• …and {extra} more.")
    return lines


def compose_briefing(now: datetime, notes: list[dict[str, Any]]) -> str:
    today = now.date()
    due = due_notes(notes, today)
    due_ids = {row["id"] for row in due}
    rest = [row for row in notes if row["id"] not in due_ids]
    sections = [
        f"Today, {now.strftime('%A')}, {day_label(today)}",
        "*Calendar*\n" + "\n".join(_calendar_lines(now)),
        "*Reminders*\n" + "\n".join(_reminder_lines(now)),
    ]
    if due:
        sections.append("*Due*\n" + "\n".join(note_line(row, today) for row in due))
    sections.append("*Open*\n" + "\n".join(_open_lines(rest, today, bool(due))))
    return "\n\n".join(sections)


def briefing_nudges(now: datetime) -> list[Due]:
    if now < at_clock(now, briefing_at()):
        return []
    today = now.date()
    notes = open_notes()

    def chased() -> None:
        for row in due_notes(notes, today):
            mark_chased(row["id"], today)

    return [
        Due(
            key=briefing_key(today),
            compose=lambda: Message(compose_briefing(now, notes)),
            expires_at=next_midnight(now),
            on_sent=chased,
        )
    ]
