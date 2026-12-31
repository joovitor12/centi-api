"""The user's Google account: where its credentials live, the agent's Calendar and Gmail tools,
and plain reads for Centi's own Nudges. Reads never open a browser and raise GoogleError on failure."""

import json
from datetime import datetime, timedelta
from os import getenv
from pathlib import Path
from typing import Any, Optional

from app.clock import ZONE
from db.session import ROOT
from tools.calendar import CentiCalendarTools

from agno.tools.google.auth import AuthConfig
from agno.tools.google.gmail import GmailTools

CALENDAR_SCOPES = [
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar",
]
GMAIL_READ_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_COMPOSE_SCOPE = "https://www.googleapis.com/auth/gmail.compose"
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
# Reconnect asks for read plus compose. Inbox reads stay on readonly so an old token still works.
GMAIL_SCOPE = [GMAIL_READ_SCOPE, GMAIL_COMPOSE_SCOPE]
GMAIL_SEND_SCOPES = {
    GMAIL_COMPOSE_SCOPE,
    GMAIL_SEND_SCOPE,
    "https://www.googleapis.com/auth/gmail.modify",
    "https://mail.google.com/",
}


class GoogleError(RuntimeError):
    pass


def google_dir() -> Path:
    """Local secrets stay in .secrets. On Render they live on the persistent disk."""
    root = getenv("CENTI_DATA_DIR", "").strip()
    path = Path(root) / "google" if root else ROOT / ".secrets" / "google"
    path.mkdir(parents=True, exist_ok=True)
    return path


def credentials_path() -> Path:
    configured = getenv("GOOGLE_CREDENTIALS_PATH")
    if configured:
        return Path(configured)
    directory = google_dir()
    preferred = directory / "credentials.json"
    if preferred.is_file():
        return preferred
    downloaded = sorted(directory.glob("client_secret*.json"))
    return downloaded[0] if downloaded else preferred


def calendar_token_path() -> Path:
    return Path(getenv("GOOGLE_TOKEN_PATH") or google_dir() / "token.json")


def gmail_token_path() -> Path:
    return google_dir() / "gmail_token.json"


def gmail_connected() -> bool:
    return gmail_token_path().is_file()


def gmail_token_scopes() -> set[str]:
    path = gmail_token_path()
    if not path.is_file():
        return set()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    scopes = payload.get("scopes") or payload.get("granted_scopes") or []
    if isinstance(scopes, str):
        scopes = scopes.split()
    return {str(scope) for scope in scopes}


def seed_from_env() -> None:
    """Write credentials and tokens given as env values to the paths the tools read, unless a file is already there."""
    for env_name, path in (
        ("GOOGLE_CREDENTIALS_JSON", credentials_path()),
        ("GOOGLE_TOKEN_JSON", calendar_token_path()),
        ("GMAIL_TOKEN_JSON", gmail_token_path()),
    ):
        value = getenv(env_name, "").strip()
        if value and not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value, encoding="utf-8")


def _auth(interactive: bool) -> AuthConfig:
    return AuthConfig(interactive=interactive and not getenv("RENDER"))


def build_calendar(interactive: bool = True) -> CentiCalendarTools:
    """Calendar tools. Locally the first run may open a browser to sign in; on Render it never does."""
    return CentiCalendarTools(
        credentials_path=str(credentials_path()),
        token_path=str(calendar_token_path()),
        auth=_auth(interactive),
        quick_add_event=True,
    )


def build_gmail(interactive: bool = True) -> GmailTools:
    """Gmail read tools. Sending goes through the Slack draft tools, not these."""
    return GmailTools(
        credentials_path=str(credentials_path()),
        token_path=str(gmail_token_path()),
        auth=_auth(interactive),
        scopes=[GMAIL_READ_SCOPE],
        oauth_port=0,
        max_results=12,
        max_body_length=400,
        get_latest_emails=True,
        get_emails_from_user=True,
        get_unread_emails=True,
        get_starred_emails=False,
        get_emails_by_context=True,
        get_emails_by_date=True,
        get_emails_by_thread=False,
        search_emails=True,
        get_message=True,
        mark_email_as_read=False,
        mark_email_as_unread=False,
        star_email=False,
        unstar_email=False,
        archive_email=False,
        create_draft_email=False,
        send_email=False,
        send_email_reply=False,
        list_custom_labels=False,
        apply_label=False,
        remove_label=False,
        delete_custom_label=False,
        get_thread=False,
        search_threads=False,
        get_draft=False,
        list_drafts=False,
        send_draft=False,
        update_draft=False,
        list_labels=False,
        download_attachment=False,
    )


def _payload(raw: str, what: str) -> dict[str, Any]:
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError) as error:
        raise GoogleError(f"{what} returned an unreadable reply: {error}") from error
    if not isinstance(payload, dict):
        raise GoogleError(f"{what} returned an unexpected reply")
    if payload.get("error"):
        raise GoogleError(f"{what} failed: {payload['error']}")
    return payload


def calendar_events(start: datetime, end: datetime, limit: int = 20) -> list[dict[str, Any]]:
    try:
        raw = build_calendar(interactive=False).list_events(
            limit=limit, start_date=start.isoformat(), end_date=end.isoformat()
        )
    except Exception as error:
        failure = GoogleError(f"Calendar lookup failed: {error}")
        _offer_reconnect(failure)
        raise failure from error
    try:
        events = _payload(raw, "Calendar lookup").get("events") or []
    except GoogleError as error:
        _offer_reconnect(error)
        raise
    return [event for event in events if isinstance(event, dict)]


def event_time(event: dict[str, Any], edge: str = "start") -> Optional[datetime]:
    """When an event starts or ends, in the Home time zone. None for all-day events."""
    raw = (event.get(edge) or {}).get("dateTime")
    if not raw:
        return None
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZONE)
    return parsed.astimezone(ZONE)


def _busy_spans(
    events: list[dict[str, Any]], start: datetime, end: datetime
) -> list[tuple[datetime, datetime]]:
    """Timed events clipped to [start, end). All-day events have no dateTime, so they stay free."""
    spans: list[tuple[datetime, datetime]] = []
    for event in events:
        if event.get("status") == "cancelled":
            continue
        busy_start, busy_end = event_time(event, "start"), event_time(event, "end")
        if busy_start is None or busy_end is None or busy_end <= start or busy_start >= end:
            continue
        spans.append((max(busy_start, start), min(busy_end, end)))
    spans.sort()
    merged: list[tuple[datetime, datetime]] = []
    for span_start, span_end in spans:
        if merged and span_start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], span_end))
        else:
            merged.append((span_start, span_end))
    return merged


def free_gaps(
    events: list[dict[str, Any]], start: datetime, end: datetime
) -> list[tuple[datetime, datetime]]:
    """Open intervals in [start, end) that do not overlap a timed event."""
    gaps: list[tuple[datetime, datetime]] = []
    cursor = start
    for busy_start, busy_end in _busy_spans(events, start, end):
        if busy_start > cursor:
            gaps.append((cursor, busy_start))
        cursor = max(cursor, busy_end)
    if cursor < end:
        gaps.append((cursor, end))
    return gaps


def first_block(
    events: list[dict[str, Any]], start: datetime, end: datetime, minutes: int
) -> Optional[tuple[datetime, datetime]]:
    """The earliest free stretch long enough for a block of `minutes`, or None."""
    need = timedelta(minutes=minutes)
    for gap_start, gap_end in free_gaps(events, start, end):
        if gap_end - gap_start >= need:
            return gap_start, gap_start + need
    return None


def inbox_mail(query: str, limit: int = 12) -> list[dict[str, str]]:
    """Messages matching a Gmail query, trimmed to sender, subject and a short snippet."""
    try:
        raw = build_gmail(interactive=False).search_emails(query=query, count=limit)
    except Exception as error:
        failure = GoogleError(f"Inbox lookup failed: {error}")
        _offer_reconnect(failure)
        raise failure from error
    try:
        emails = _payload(raw, "Inbox lookup").get("emails") or []
    except GoogleError as error:
        _offer_reconnect(error)
        raise
    return [
        {
            "from": str(item.get("from") or "")[:120],
            "subject": str(item.get("subject") or "(no subject)")[:160],
            "snippet": " ".join(str(item.get("body") or "").split())[:180],
        }
        for item in emails
        if isinstance(item, dict)
    ]


def _offer_reconnect(error: Exception) -> None:
    """Ask the Slack reconnect flow to send a sign-in link. Failures here must not hide the Google error."""
    try:
        from app.google_oauth import offer_reconnect_on_auth_failure

        offer_reconnect_on_auth_failure(error)
    except Exception:
        return
