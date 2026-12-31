"""Slack email drafts. Gmail sends only the stored draft, and only after the user confirms."""

import base64
import json
from email.mime.text import MIMEText
from typing import Any, Optional

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from db.nudges import get_setting, set_setting
from tools.google_account import (
    GMAIL_SEND_SCOPES,
    GoogleError,
    gmail_connected,
    gmail_token_path,
    gmail_token_scopes,
)

from agno.tools import Toolkit

PENDING_KEY = "email_draft"
RECONNECT = "Reconnect Google so Centi can send mail. The current Gmail token is read-only."
NOT_CONNECTED = "Gmail is not connected. Connect Google before sending mail."

INSTRUCTIONS = (
    "When the user asks you to write or reply to an email, call draft_email and show that draft in Slack: "
    "to, subject, body, and the thread if it is a reply. "
    "Do not send until the user clearly confirms, for example send it or pode enviar. "
    "If they edit the draft, call draft_email again with the edited text, show it, and wait. "
    "After they confirm, call send_pending_email with confirmed true. "
    "Send only the saved draft. Do not change the body at send time. "
    "Do not delete or relabel mail."
)


def pending_draft() -> Optional[dict[str, str]]:
    raw = get_setting(PENDING_KEY)
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def save_draft(draft: dict[str, str]) -> None:
    set_setting(PENDING_KEY, json.dumps(draft))


def clear_draft() -> None:
    set_setting(PENDING_KEY, "")


def send_block_reason() -> Optional[str]:
    if not gmail_connected():
        return NOT_CONNECTED
    scopes = gmail_token_scopes()
    if scopes and not (scopes & GMAIL_SEND_SCOPES):
        return RECONNECT
    return None


def send_gmail(draft: dict[str, str]) -> dict[str, Any]:
    """Send one stored draft through Gmail. Tests replace this."""
    blocked = send_block_reason()
    if blocked:
        raise GoogleError(blocked)
    creds = Credentials.from_authorized_user_file(str(gmail_token_path()))
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    granted = set(getattr(creds, "scopes", None) or []) | set(getattr(creds, "granted_scopes", None) or [])
    if granted and not (granted & GMAIL_SEND_SCOPES):
        raise GoogleError(RECONNECT)
    message = MIMEText(draft["body"], "plain")
    message["to"] = draft["to"]
    message["from"] = "me"
    message["subject"] = draft["subject"]
    thread_id = draft.get("thread_id") or ""
    message_id = draft.get("message_id") or ""
    if thread_id and message_id:
        message["In-Reply-To"] = message_id
        message["References"] = message_id
    payload: dict[str, Any] = {"raw": base64.urlsafe_b64encode(message.as_bytes()).decode()}
    if thread_id:
        payload["threadId"] = thread_id
    try:
        service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        return service.users().messages().send(userId="me", body=payload).execute()
    except HttpError as error:
        status = getattr(error.resp, "status", None)
        if status in {401, 403}:
            raise GoogleError(RECONNECT) from error
        raise GoogleError(f"Gmail send failed: {error}") from error


class EmailTools(Toolkit):
    def __init__(self) -> None:
        super().__init__(name="email", instructions=INSTRUCTIONS, add_instructions=True, tools=[])
        self.register(self.draft_email)
        self.register(self.send_pending_email)

    def draft_email(
        self,
        to: str,
        subject: str,
        body: str,
        thread_id: str = "",
        message_id: str = "",
    ) -> str:
        """Save the email draft to show in Slack. Does not send.

        Args:
            to (str): Recipient email address.
            subject (str): Email subject.
            body (str): Email body, exactly as it should be sent.
            thread_id (str): Gmail thread id when this is a reply. Empty for a new email.
            message_id (str): Gmail message id being replied to. Empty for a new email.
        """
        draft = {
            "to": to.strip(),
            "subject": subject.strip(),
            "body": body.strip(),
            "thread_id": thread_id.strip(),
            "message_id": message_id.strip(),
        }
        if not draft["to"] or "@" not in draft["to"]:
            return json.dumps({"error": "A draft needs a recipient email address."})
        if not draft["subject"]:
            return json.dumps({"error": "A draft needs a subject."})
        if not draft["body"]:
            return json.dumps({"error": "A draft needs a body."})
        if draft["thread_id"] and not draft["subject"].lower().startswith("re:"):
            draft["subject"] = f"Re: {draft['subject']}"
        save_draft(draft)
        shown = {"to": draft["to"], "subject": draft["subject"], "body": draft["body"], "sent": False}
        if draft["thread_id"]:
            shown["thread_id"] = draft["thread_id"]
            shown["reply"] = True
        blocked = send_block_reason()
        if blocked:
            shown["error"] = blocked
        return json.dumps(shown)

    def send_pending_email(self, confirmed: bool = False) -> str:
        """Send the saved Slack draft through Gmail. Call only after the user clearly confirms.

        Args:
            confirmed (bool): True only after the user clearly confirmed, for example send it or pode enviar.
        """
        if confirmed is not True and str(confirmed).strip().lower() != "true":
            return json.dumps({"error": "Do not send until the user clearly confirms.", "sent": False})
        draft = pending_draft()
        if not draft:
            return json.dumps({"error": "There is no saved email draft to send.", "sent": False})
        blocked = send_block_reason()
        if blocked:
            return json.dumps({"error": blocked, "sent": False})
        try:
            sent = send_gmail(draft)
        except GoogleError as error:
            return json.dumps({"error": str(error), "sent": False})
        except Exception as error:
            return json.dumps({"error": f"Gmail send failed: {error}", "sent": False})
        clear_draft()
        return json.dumps(
            {
                "sent": True,
                "to": draft["to"],
                "subject": draft["subject"],
                "body": draft["body"],
                "id": sent.get("id"),
            }
        )
