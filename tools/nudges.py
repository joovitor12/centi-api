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
    "If they name a day, pass due as YYYY-MM-DD or a weekday such as sexta. "
    "The note stays open until finish_note, appears in the morning briefing and the evening summary, and Centi chases it in Slack "
    "on that day and each day after until it is done. "
    "A clock time still uses remind, not note. "
    "When the user says an item is done or should be dropped, call finish_note with the id, the list number from the evening summary, or enough of the note text. "
    "When the user postpones a note, call postpone_note. Leave due empty to move it to tomorrow, or pass the day they named. "
    "Do not create a calendar event for a loose note, and do not store that task only in long-term memory."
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
