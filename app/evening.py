from datetime import date, datetime, timedelta
from typing import Any

import app.briefing as briefing
from app.clock import at_clock, day_label, next_midnight
from app.delivery import Due, Message
from db.nudges import open_notes
from tools.nudges import evening_at


def evening_key(day: date) -> str:
    return f"evening:{day.isoformat()}"


def _numbered(row: dict[str, Any], today: date, number: int) -> str:
    return f"• {number}. {briefing.note_line(row, today)[2:]}"


def _section(title: str, rows: list[tuple[int, dict[str, Any]]], today: date, empty: str) -> str:
    if not rows:
        return f"*{title}*\n• {empty}"
    shown = rows[:20]
    lines = [_numbered(row, today, number) for number, row in shown]
    extra = len(rows) - len(shown)
    if extra:
        lines.append(f"• …and {extra} more.")
    return f"*{title}*\n" + "\n".join(lines)


def compose_evening(now: datetime, notes: list[dict[str, Any]]) -> str:
    today = now.date()
    tomorrow = today + timedelta(days=1)
    numbered = list(enumerate(notes, start=1))
    due_today = [(n, row) for n, row in numbered if row.get("due_on") and date.fromisoformat(row["due_on"]) <= today]
    due_tomorrow = [(n, row) for n, row in numbered if row.get("due_on") == tomorrow.isoformat()]
    taken = {row["id"] for _, row in due_today + due_tomorrow}
    rest = [(n, row) for n, row in numbered if row["id"] not in taken]
    sections = [
        f"Evening, {now.strftime('%A')}, {day_label(today)}",
        _section("Due today", due_today, today, "Nothing due today."),
        _section("Due tomorrow", due_tomorrow, today, "Nothing due tomorrow."),
        _section("Open", rest, today, "Nothing else open." if notes else "Nothing open."),
        "*Tomorrow*\n" + "\n".join(briefing._calendar_lines(now, tomorrow)),
        "Reply done 1 to finish a note, or postpone 1. Name a day to postpone further, such as postpone 1 to Friday.",
    ]
    return "\n\n".join(sections)


def evening_nudges(now: datetime) -> list[Due]:
    if now < at_clock(now, evening_at()):
        return []
    today = now.date()
    notes = open_notes()
    return [
        Due(
            key=evening_key(today),
            compose=lambda: Message(compose_evening(now, notes)),
            expires_at=next_midnight(now),
        )
    ]
