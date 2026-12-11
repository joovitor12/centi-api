import datetime
import json
import textwrap
import uuid
from os import getenv
from pathlib import Path
from typing import Any, Dict, List, Optional, Union, cast

from db.session import ROOT

from googleapiclient.discovery import Resource
from googleapiclient.errors import HttpError

from agno.tools.google.calendar import CALENDAR_INSTRUCTIONS, GoogleCalendarTools, authenticate
from agno.utils.log import log_debug, log_error

RECURRENCE_PREFIXES = ("RRULE:", "RDATE:", "EXDATE:", "EXRULE:")
REMINDER_METHODS = ("popup", "email")
MAX_REMINDERS = 5
MAX_REMINDER_MINUTES = 40320

EXTRA_INSTRUCTIONS = textwrap.dedent("""\
    ## Recurrence and reminders
    - Repeating events: pass recurrence on create_event, for example ["RRULE:FREQ=WEEKLY;BYDAY=MO"].
    - Reminders: pass reminder_minutes, for example [30] for 30 minutes before the start.
      reminder_method is "popup" (notification, the default) or "email". At most 5 reminders,
      each from 0 to 40320 minutes.
    - On update_event, omit recurrence and reminder_minutes to leave them unchanged.
      Pass an empty list to clear them: recurrence becomes a single event, reminders go back
      to the calendar default.
    - Change a recurrence rule on the series master id, not on a single instance id.""")


def _as_list(value: Union[str, int, List[Any], None]) -> Optional[List[Any]]:
    if value is None:
        return None
    if isinstance(value, list):
        return value
    return [value]


def _normalize_recurrence(recurrence: Union[str, List[str], None]) -> tuple[Optional[List[str]], Optional[str]]:
    rules = _as_list(recurrence)
    if rules is None:
        return None, None

    normalized: List[str] = []
    for rule in rules:
        text = str(rule).strip()
        if not text:
            continue
        if not text.upper().startswith(RECURRENCE_PREFIXES):
            text = f"RRULE:{text}"
        if text.upper().startswith("RRULE:") and "FREQ=" not in text.upper():
            return None, f"Invalid recurrence rule (missing FREQ): {rule}"
        normalized.append(text)
    return normalized, None


def _reminders_body(
    reminder_minutes: Union[int, List[int], None],
    reminder_method: str,
) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    minutes = _as_list(reminder_minutes)
    if minutes is None:
        return None, None

    method = reminder_method.strip().lower()
    if method not in REMINDER_METHODS:
        return None, 'reminder_method must be "popup" or "email".'

    if len(minutes) > MAX_REMINDERS:
        return None, f"Google Calendar allows at most {MAX_REMINDERS} reminders."

    if len(minutes) == 0:
        return {"useDefault": True}, None

    overrides: List[Dict[str, Any]] = []
    for minute in minutes:
        if isinstance(minute, bool) or not isinstance(minute, int):
            return None, "Each reminder must be an integer number of minutes."
        if minute < 0 or minute > MAX_REMINDER_MINUTES:
            return None, f"Each reminder must be from 0 to {MAX_REMINDER_MINUTES} minutes."
        overrides.append({"method": method, "minutes": minute})
    return {"useDefault": False, "overrides": overrides}, None


def _date_time(value: str) -> tuple[Optional[str], Optional[str]]:
    try:
        parsed = datetime.datetime.fromisoformat(value)
    except ValueError:
        return None, f"Invalid datetime format: {value}. Use ISO format (YYYY-MM-DDTHH:MM:SS)."
    if parsed.tzinfo is None:
        return parsed.strftime("%Y-%m-%dT%H:%M:%S"), None
    return parsed.isoformat(), None


class CentiCalendarTools(GoogleCalendarTools):
    """Google Calendar tools that can also set a recurrence rule and reminders."""

    def __init__(self, instructions: Optional[str] = None, **kwargs: Any):
        if instructions is None:
            instructions = f"{CALENDAR_INSTRUCTIONS}\n{EXTRA_INSTRUCTIONS}"
        super().__init__(instructions=instructions, **kwargs)

    @authenticate
    def create_event(
        self,
        start_date: str = "",
        end_date: str = "",
        title: Optional[str] = None,
        description: Optional[str] = None,
        location: Optional[str] = None,
        timezone: Optional[str] = "America/Sao_Paulo",
        attendees: Optional[List[str]] = None,
        add_google_meet_link: Optional[bool] = False,
        notify_attendees: Optional[bool] = False,
        recurrence: Optional[Union[str, List[str]]] = None,
        reminder_minutes: Optional[Union[int, List[int]]] = None,
        reminder_method: str = "popup",
    ) -> str:
        """
        Create a new event in the Google Calendar.

        Args:
            start_date (str): Start date and time in ISO format (YYYY-MM-DDTHH:MM:SS)
            end_date (str): End date and time in ISO format (YYYY-MM-DDTHH:MM:SS)
            title (Optional[str]): Title/summary of the event
            description (Optional[str]): Detailed description of the event
            location (Optional[str]): Location of the event
            timezone (Optional[str]): Timezone for the event (default: America/Sao_Paulo)
            attendees (Optional[List[str]]): List of attendee email addresses
            add_google_meet_link (Optional[bool]): Whether to add a Google Meet video link
            notify_attendees (Optional[bool]): Whether to send email notifications to attendees
            recurrence (Optional[Union[str, List[str]]]): RRULE, RDATE, or EXDATE lines for a repeating event. Example: ["RRULE:FREQ=WEEKLY;BYDAY=MO"] for every Monday. A bare rule such as "FREQ=WEEKLY;BYDAY=MO" is accepted.
            reminder_minutes (Optional[Union[int, List[int]]]): Minutes before the start to remind the user. Example: [30] for 30 minutes before. Omit to keep the calendar's default reminders.
            reminder_method (str): How to deliver those reminders: "popup" (notification, default) or "email".

        Returns:
            str: JSON string containing the created event or error message
        """
        try:
            start_time, start_error = _date_time(start_date)
            end_time, end_error = _date_time(end_date)
            if start_error or end_error or start_time is None or end_time is None:
                return json.dumps({"error": start_error or end_error})

            rules, recurrence_error = _normalize_recurrence(recurrence)
            if recurrence_error:
                return json.dumps({"error": recurrence_error})
            reminders, reminder_error = _reminders_body(reminder_minutes, reminder_method)
            if reminder_error:
                return json.dumps({"error": reminder_error})

            event: Dict[str, Any] = {
                "summary": title,
                "location": location,
                "description": description,
                "start": {"dateTime": start_time, "timeZone": timezone},
                "end": {"dateTime": end_time, "timeZone": timezone},
                "attendees": [{"email": attendee} for attendee in attendees] if attendees else [],
            }
            if rules:
                event["recurrence"] = rules
            if reminders is not None:
                event["reminders"] = reminders
            if add_google_meet_link:
                event["conferenceData"] = {
                    "createRequest": {"requestId": str(uuid.uuid4()), "conferenceSolutionKey": {"type": "hangoutsMeet"}}
                }
            event = {key: value for key, value in event.items() if value is not None}

            send_updates = "all" if notify_attendees and attendees else "none"
            service = cast(Resource, self.service)
            event_result = (
                service.events()
                .insert(
                    calendarId=self.calendar_id,
                    body=event,
                    conferenceDataVersion=1 if add_google_meet_link else 0,
                    sendUpdates=send_updates,
                )
                .execute()
            )
            log_debug(f"Event created successfully in calendar {self.calendar_id}. Event ID: {event_result['id']}")
            return json.dumps(event_result)
        except HttpError as error:
            log_error(f"An error occurred: {error}")
            return json.dumps({"error": f"An error occurred: {error}"})

    @authenticate
    def update_event(
        self,
        event_id: str = "",
        title: Optional[str] = None,
        description: Optional[str] = None,
        location: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        timezone: Optional[str] = None,
        attendees: Optional[List[str]] = None,
        notify_attendees: Optional[bool] = False,
        recurrence: Optional[Union[str, List[str]]] = None,
        reminder_minutes: Optional[Union[int, List[int]]] = None,
        reminder_method: str = "popup",
    ) -> str:
        """
        Update an existing event in the Google Calendar.

        Args:
            event_id (str): ID of the event to update. Use the series master id when changing recurrence.
            title (Optional[str]): New title/summary
            description (Optional[str]): New description
            location (Optional[str]): New location
            start_date (Optional[str]): New start date/time in ISO format
            end_date (Optional[str]): New end date/time in ISO format
            timezone (Optional[str]): New timezone
            attendees (Optional[List[str]]): Updated list of attendee email addresses
            notify_attendees (Optional[bool]): Whether to send email notifications
            recurrence (Optional[Union[str, List[str]]]): Replacement RRULE, RDATE, or EXDATE lines. Omit to leave the recurrence unchanged. Pass an empty list to turn a series into a single event.
            reminder_minutes (Optional[Union[int, List[int]]]): Replacement reminders, in minutes before the start. Example: [30]. Omit to leave reminders unchanged. Pass an empty list to restore the calendar default.
            reminder_method (str): How to deliver the replacement reminders: "popup" (default) or "email".

        Returns:
            str: JSON string containing the updated event or error message
        """
        try:
            rules, recurrence_error = _normalize_recurrence(recurrence)
            if recurrence_error:
                return json.dumps({"error": recurrence_error})
            reminders, reminder_error = _reminders_body(reminder_minutes, reminder_method)
            if reminder_error:
                return json.dumps({"error": reminder_error})

            service = cast(Resource, self.service)
            event = service.events().get(calendarId=self.calendar_id, eventId=event_id).execute()

            if title is not None:
                event["summary"] = title
            if description is not None:
                event["description"] = description
            if location is not None:
                event["location"] = location
            if attendees is not None:
                event["attendees"] = [{"email": attendee} for attendee in attendees]
            if rules is not None:
                event["recurrence"] = rules
            if reminders is not None:
                event["reminders"] = reminders

            if start_date:
                start_time, start_error = _date_time(start_date)
                if start_error or start_time is None:
                    return json.dumps({"error": start_error})
                event["start"]["dateTime"] = start_time
                if timezone:
                    event["start"]["timeZone"] = timezone

            if end_date:
                end_time, end_error = _date_time(end_date)
                if end_error or end_time is None:
                    return json.dumps({"error": end_error})
                event["end"]["dateTime"] = end_time
                if timezone:
                    event["end"]["timeZone"] = timezone

            send_updates = "all" if notify_attendees and attendees else "none"
            updated_event = (
                service.events()
                .update(calendarId=self.calendar_id, eventId=event_id, body=event, sendUpdates=send_updates)
                .execute()
            )
            log_debug(f"Event {event_id} updated successfully.")
            return json.dumps(updated_event)
        except HttpError as error:
            log_error(f"An error occurred while updating event: {error}")
            return json.dumps({"error": f"An error occurred: {error}"})


def google_credentials_path(directory: Path) -> str:
    configured = getenv("GOOGLE_CREDENTIALS_PATH")
    if configured:
        return configured
    preferred = directory / "credentials.json"
    if preferred.is_file():
        return str(preferred)
    downloaded = sorted(directory.glob("client_secret*.json"))
    if downloaded:
        return str(downloaded[0])
    return str(preferred)


def google_dir() -> Path:
    """Local secrets stay in .secrets. On Render they live on the persistent disk."""
    if getenv("CENTI_DATA_DIR", "").strip():
        path = Path(getenv("CENTI_DATA_DIR", "").strip()) / "google"
    else:
        path = ROOT / ".secrets" / "google"
    path.mkdir(parents=True, exist_ok=True)
    return path


def open_calendar() -> CentiCalendarTools:
    """Calendar client that reads the saved token and never opens a browser."""
    calendar = build_calendar()
    auth = getattr(calendar, "_auth", None)
    if auth is not None:
        auth.interactive = False
    return calendar


def build_calendar() -> CentiCalendarTools:
    directory = google_dir()
    calendar = CentiCalendarTools(
        credentials_path=google_credentials_path(directory),
        token_path=getenv("GOOGLE_TOKEN_PATH", str(directory / "token.json")),
        quick_add_event=True,
    )
    if getenv("RENDER") and getattr(calendar, "_auth", None) is not None:
        calendar._auth.interactive = False
    return calendar
