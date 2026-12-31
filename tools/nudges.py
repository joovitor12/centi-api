import json
import re
import unicodedata
from datetime import date, datetime, timedelta
from secrets import token_hex
from typing import Optional

from app.clock import ZONE, at_clock, daily_time, parse_clock
from db.nudges import (
    NoMatch,
    add_note,
    add_reminder,
    cancel_reminder as cancel_stored,
    finish_note as finish_stored,
    get_setting,
    open_notes,
    pending_reminders,
    postpone_note as postpone_stored,
    set_setting,
)
from tools.google_account import GoogleError, build_calendar, calendar_events, first_block, free_gaps

from agno.tools import Toolkit

INSTRUCTIONS = (
    "Slack reminders ping the user in the Centi direct message at a chosen time. "
    "When the user asks to be reminded, pinged, or told at a time, call remind. "
    "Pass when as an ISO datetime in America/Sao_Paulo, or as HH:MM for the next time that clock shows. "
    "The message is the text Centi should send. "
    "Do not create a calendar event for a reminder unless the user also wants it on the calendar. "
    "A morning briefing is sent on its own. Change its time with set_briefing_time only when the user asks. "
    "An evening summary is sent on its own. Change its time with set_evening_time only when the user asks. "
    "To cancel, call list_reminders and then cancel_reminder with the id. "
    "Loose notes have no clock time. When the user says to note, jot, or remember a task, call note once per item. "
    "After a calendar event, when the user names an action, call note once per action. "
    "If they name a day, pass due as YYYY-MM-DD or a weekday such as sexta. "
    "The note stays open until finish_note, appears in the morning briefing and the evening summary, and Centi chases it in Slack "
    "on that day and each day after until it is done. "
    "A clock time still uses remind, not note. "
    "When the user says an item is done or should be dropped, call finish_note with the id, the list number from the evening summary, or enough of the note text. "
    "When the user postpones a note, call postpone_note. Leave due empty to move it to tomorrow, or pass the day they named. "
    "Do not store a loose note only in long-term memory. "
    "When the user asks to plan the day, or to put a due note on the calendar, call propose_note_block. "
    "Default the block to 30 minutes unless they name a duration. Propose the time and wait. "
    "Call create_note_block only after they agree. Do not create a block unless they asked. "
    "Do not move or delete existing meetings to make room. If there is no gap before the day ends, say so. "
    "The note stays open until finish_note; the calendar event is only the time block."
)

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_WEEKDAYS = {
    "monday": 0,
    "segunda": 0,
    "segunda-feira": 0,
    "tuesday": 1,
    "terca": 1,
    "terca-feira": 1,
    "wednesday": 2,
    "quarta": 2,
    "quarta-feira": 2,
    "thursday": 3,
    "quinta": 3,
    "quinta-feira": 3,
    "friday": 4,
    "sexta": 4,
    "sexta-feira": 4,
    "saturday": 5,
    "sabado": 5,
    "sunday": 6,
    "domingo": 6,
}


def _fold(value: str) -> str:
    text = unicodedata.normalize("NFKD", value.strip().lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def parse_due(value: str, today: Optional[date] = None) -> Optional[str]:
    text = _fold(value)
    if not text:
        return None
    current = today or datetime.now(ZONE).date()
    if text in {"today", "hoje"}:
        return current.isoformat()
    if text in {"tomorrow", "amanha"}:
        return (current + timedelta(days=1)).isoformat()
    if _DATE.fullmatch(text):
        parsed = date.fromisoformat(text)
    else:
        weekday = _WEEKDAYS.get(text)
        if weekday is None:
            raise ValueError("Use a date such as 2026-12-18, or a weekday such as sexta.")
        parsed = current + timedelta(days=(weekday - current.weekday()) % 7)
    if parsed < current:
        raise ValueError("That day has already passed. Choose today or a later day.")
    return parsed.isoformat()


def parse_when(value: str, now: Optional[datetime] = None) -> datetime:
    text = value.strip()
    moment = now or datetime.now(ZONE)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=ZONE)
    clock = parse_clock(text)
    if clock:
        due = at_clock(moment, clock)
        if due <= moment:
            due += timedelta(days=1)
        return due
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as error:
        raise ValueError("Use an ISO datetime (YYYY-MM-DDTHH:MM:SS) or a clock time such as 18:00.") from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZONE)
    return parsed.astimezone(ZONE)


def briefing_at() -> str:
    return daily_time(get_setting("briefing_at"), "CENTI_BRIEFING_AT")


def evening_at() -> str:
    return daily_time(get_setting("evening_at"), "CENTI_EVENING_AT", "18:00")


def _due_note(named: str) -> tuple[Optional[dict], Optional[str]]:
    key = named.strip()
    if not key:
        return None, "Say which note to put on the calendar."
    rows = open_notes()
    by_id = [row for row in rows if row["id"] == key]
    if by_id:
        note = by_id[0]
    else:
        folded = key.casefold()
        exact = [row for row in rows if row["text"].casefold() == folded]
        partial = exact or [row for row in rows if folded in row["text"].casefold()]
        if len(partial) > 1:
            return None, "More than one open note matches. Name one by id."
        if not partial:
            return None, f"No open note matches {key}."
        note = partial[0]
    if not note.get("due_on"):
        return None, "That note has no due day."
    return note, None


def _block_window(note: dict, day: str) -> tuple[Optional[tuple[datetime, datetime]], Optional[str]]:
    try:
        chosen = parse_due(day) if day.strip() else note["due_on"]
    except ValueError as error:
        return None, str(error)
    if not chosen:
        return None, "That note has no due day."
    now = datetime.now(ZONE)
    if date.fromisoformat(chosen) < now.date():
        chosen = now.date().isoformat()
    # shortcut: an empty future day can propose from midnight, add working hours if that becomes a problem
    start = datetime.fromisoformat(chosen).replace(tzinfo=ZONE)
    end = start + timedelta(days=1)
    if start.date() == now.date():
        start = max(start, now.replace(second=0, microsecond=0))
    if start >= end:
        return None, "No free gap left before that day ends."
    return (start, end), None


class NudgeTools(Toolkit):
    def __init__(self) -> None:
        super().__init__(name="nudges", instructions=INSTRUCTIONS, add_instructions=True, tools=[])
        self.register(self.remind)
        self.register(self.list_reminders)
        self.register(self.cancel_reminder)
        self.register(self.set_briefing_time)
        self.register(self.set_evening_time)
        self.register(self.note)
        self.register(self.list_notes)
        self.register(self.finish_note)
        self.register(self.postpone_note)
        self.register(self.propose_note_block)
        self.register(self.create_note_block)

    def remind(self, when: str, message: str) -> str:
        """Send a Slack message at a specific time.

        Args:
            when (str): When to send it. ISO datetime in America/Sao_Paulo, such as 2026-12-11T18:00:00, or a clock time such as 18:00 for the next time that hour shows.
            message (str): The text to send in the Centi direct message.
        """
        text = message.strip()
        if not text:
            return json.dumps({"error": "A reminder needs a message."})
        try:
            due = parse_when(when)
        except ValueError as error:
            return json.dumps({"error": str(error)})
        if due <= datetime.now(ZONE) - timedelta(minutes=1):
            return json.dumps({"error": "That time has already passed. Choose a future time."})
        reminder_id = token_hex(4)
        add_reminder(reminder_id, text, due)
        return json.dumps(
            {"id": reminder_id, "due_at": due.isoformat(timespec="seconds"), "message": text, "timezone": ZONE.key}
        )

    def list_reminders(self) -> str:
        """List Slack reminders that have not been sent yet."""
        items = []
        for row in pending_reminders():
            due = datetime.fromisoformat(row["due_at"]).astimezone(ZONE)
            items.append(
                {
                    "id": row["id"],
                    "due_at": due.strftime("%Y-%m-%d %H:%M"),
                    "message": row["message"],
                }
            )
        return json.dumps({"reminders": items, "briefing_at": briefing_at(), "evening_at": evening_at()})

    def cancel_reminder(self, reminder_id: str) -> str:
        """Cancel a Slack reminder that has not been sent.

        Args:
            reminder_id (str): The id returned by remind or list_reminders.
        """
        if cancel_stored(reminder_id.strip()):
            return json.dumps({"cancelled": reminder_id.strip()})
        return json.dumps({"error": f"No pending reminder with id {reminder_id.strip()}."})

    def set_briefing_time(self, time: str) -> str:
        """Change the daily Slack briefing time.

        Args:
            time (str): 24-hour clock time in America/Sao_Paulo, such as 08:00.
        """
        normalized = parse_clock(time)
        if not normalized:
            return json.dumps({"error": "Use 24-hour HH:MM, such as 08:00."})
        set_setting("briefing_at", normalized)
        return json.dumps({"briefing_at": normalized, "timezone": ZONE.key})

    def set_evening_time(self, time: str) -> str:
        """Change the daily Slack evening summary time.

        Args:
            time (str): 24-hour clock time in America/Sao_Paulo, such as 18:00.
        """
        normalized = parse_clock(time)
        if not normalized:
            return json.dumps({"error": "Use 24-hour HH:MM, such as 18:00."})
        set_setting("evening_at", normalized)
        return json.dumps({"evening_at": normalized, "timezone": ZONE.key})

    def note(self, text: str, due: str = "") -> str:
        """Save a loose note. It stays open until the user finishes it. A due day makes Centi chase it in Slack from that day on.

        Args:
            text (str): The task or thing to remember, with no clock time.
            due (str): Optional day to start chasing. YYYY-MM-DD, or a weekday such as sexta. Empty when there is no deadline.
        """
        body = " ".join(text.split())
        if not body:
            return json.dumps({"error": "A note needs text."})
        if len(body) > 500:
            return json.dumps({"error": "Keep a note under 500 characters."})
        try:
            due_on = parse_due(due)
        except ValueError as error:
            return json.dumps({"error": str(error)})
        note_id = token_hex(4)
        add_note(note_id, body, due_on)
        return json.dumps({"id": note_id, "text": body, "status": "open", "due_on": due_on})

    def list_notes(self) -> str:
        """List loose notes that are still open."""
        items = [{"id": row["id"], "text": row["text"], "due_on": row.get("due_on")} for row in open_notes()]
        return json.dumps({"notes": items})

    def finish_note(self, note_id: str) -> str:
        """Mark a loose note done so it leaves the open list, the morning briefing, and the evening summary.

        Args:
            note_id (str): The id from note or list_notes, the number from the evening summary, or enough of the note text to match one open note.
        """
        key = note_id.strip()
        if not key:
            return json.dumps({"error": "Say which note is done."})
        try:
            note = finish_stored(key)
        except NoMatch as error:
            if error.candidates:
                return json.dumps({"error": "More than one open note matches. Finish one by id.", "notes": error.candidates})
            return json.dumps({"error": f"No open note matches {key}."})
        return json.dumps({"finished": note["id"], "text": note["text"]})

    def postpone_note(self, note_id: str, due: str = "") -> str:
        """Keep a loose note open and move its due day. Chase follows the new day.

        Args:
            note_id (str): The id from note or list_notes, the number from the evening summary, or enough of the note text to match one open note.
            due (str): The new due day. YYYY-MM-DD, a weekday such as sexta, today, or tomorrow. Empty means tomorrow.
        """
        key = note_id.strip()
        if not key:
            return json.dumps({"error": "Say which note to postpone."})
        try:
            due_on = parse_due(due or "tomorrow")
        except ValueError as error:
            return json.dumps({"error": str(error)})
        try:
            note = postpone_stored(key, due_on or "")
        except NoMatch as error:
            if error.candidates:
                return json.dumps({"error": "More than one open note matches. Postpone one by id.", "notes": error.candidates})
            return json.dumps({"error": f"No open note matches {key}."})
        return json.dumps({"postponed": note["id"], "text": note["text"], "due_on": note["due_on"]})

    def propose_note_block(self, note: str, day: str = "", minutes: int = 30) -> str:
        """Find a free gap for a due note. Does not create a calendar event.

        Args:
            note (str): The note id, or enough of its text to match one open note.
            day (str): Day to place it. YYYY-MM-DD or a weekday. Empty uses the note's due day.
            minutes (int): Block length. Default 30.
        """
        found, error = _due_note(note)
        if error:
            return json.dumps({"error": error})
        if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 1:
            return json.dumps({"error": "Block length must be a positive number of minutes."})
        window, window_error = _block_window(found, day)
        if window_error or window is None:
            return json.dumps({"error": window_error})
        start, end = window
        try:
            events = calendar_events(start, end, limit=20)
        except GoogleError as failure:
            return json.dumps({"error": str(failure)})
        block = first_block(events, start, end, minutes)
        if block is None:
            return json.dumps({"error": "No free gap left before that day ends."})
        block_start, block_end = block
        return json.dumps(
            {
                "note_id": found["id"],
                "title": found["text"],
                "start": block_start.isoformat(timespec="seconds"),
                "end": block_end.isoformat(timespec="seconds"),
                "minutes": minutes,
                "created": False,
            }
        )

    def create_note_block(self, note: str, start: str, end: str) -> str:
        """Create the calendar time block for a due note after the user agrees. The note stays open.

        Args:
            note (str): The note id, or enough of its text to match one open note.
            start (str): Block start, ISO datetime in America/Sao_Paulo.
            end (str): Block end, ISO datetime in America/Sao_Paulo.
        """
        found, error = _due_note(note)
        if error:
            return json.dumps({"error": error})
        try:
            block_start = parse_when(start)
            block_end = parse_when(end)
        except ValueError as failure:
            return json.dumps({"error": str(failure)})
        if block_end <= block_start:
            return json.dumps({"error": "The block must end after it starts."})
        day_start = block_start.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)
        if block_end > day_end:
            return json.dumps({"error": "The block must finish before the day ends."})
        try:
            events = calendar_events(day_start, day_end, limit=20)
        except GoogleError as failure:
            return json.dumps({"error": str(failure)})
        if not any(gap_start <= block_start and block_end <= gap_end for gap_start, gap_end in free_gaps(events, day_start, day_end)):
            return json.dumps({"error": "That time overlaps an existing event."})
        raw = build_calendar(interactive=False).create_event(
            start_date=block_start.strftime("%Y-%m-%dT%H:%M:%S"),
            end_date=block_end.strftime("%Y-%m-%dT%H:%M:%S"),
            title=found["text"],
            timezone=ZONE.key,
        )
        try:
            created = json.loads(raw)
        except (TypeError, ValueError):
            return json.dumps({"error": "Calendar create returned an unreadable reply."})
        if not isinstance(created, dict) or created.get("error"):
            return json.dumps({"error": (created.get("error") if isinstance(created, dict) else None) or "Could not create the calendar block."})
        return json.dumps(
            {
                "note_id": found["id"],
                "title": found["text"],
                "event_id": created.get("id"),
                "start": block_start.isoformat(timespec="seconds"),
                "end": block_end.isoformat(timespec="seconds"),
                "status": "open",
            }
        )
