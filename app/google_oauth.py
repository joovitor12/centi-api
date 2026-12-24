"""Google reconnect: a Slack sign-in link, then a callback that writes the Calendar and Gmail tokens."""

import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone
from os import getenv
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from app.delivery import Message
from app.slack_dm import SlackDm
from db.nudges import get_setting, set_setting
from tools.google_account import CALENDAR_SCOPES, GMAIL_SCOPE, calendar_token_path, credentials_path, gmail_token_path

from agno.utils.log import log_error, log_info

CONNECT_SCOPES = [*CALENDAR_SCOPES, *GMAIL_SCOPE]
TICKET_TTL = timedelta(minutes=15)
PENDING_KEY = "google_oauth_pending"
ACCOUNT_KEY = "google_account"
CALLBACK_PATH = "/google/callback"
CONNECT_PATH = "/google/connect"

_AUTH_MARKERS = (
    "authentication failed",
    "interactive oauth",
    "invalid_grant",
    "invalid credentials",
    "unauthorized",
)


def public_base_url() -> str:
    explicit = getenv("CENTI_PUBLIC_URL", "").strip()
    if explicit:
        return explicit.rstrip("/")
    rendered = getenv("RENDER_EXTERNAL_URL", "").strip()
    if rendered:
        return rendered.rstrip("/")
    return f"http://127.0.0.1:{getenv('PORT', '7777')}"


def redirect_uri() -> str:
    return public_base_url() + CALLBACK_PATH


def connect_url(ticket: str) -> str:
    return f"{public_base_url()}{CONNECT_PATH}?{urlencode({'ticket': ticket})}"


def is_auth_failure(error: Exception) -> bool:
    text = str(error).lower()
    return any(marker in text for marker in _AUTH_MARKERS)


def offer_reconnect_on_auth_failure(error: Exception) -> None:
    """Post one Slack sign-in link while Google Calendar or Gmail cannot authenticate."""
    if not is_auth_failure(error):
        return
    try:
        ticket = _live_ticket() or _mint_ticket()
        if _already_sent(ticket):
            return
        SlackDm().send(
            Message(
                "Google Calendar and Gmail need to be reconnected. "
                f"Open this link within 15 minutes:\n{connect_url(ticket)}"
            )
        )
        pending = _pending()
        if pending is not None:
            pending["sent"] = True
            _save_pending(pending)
        log_info("Posted a Google reconnect link to the Centi Slack DM")
    except Exception as send_error:
        log_error(f"Could not post a Google reconnect link: {send_error}")


def attach_google_oauth(app: FastAPI) -> None:
    app.add_api_route(CONNECT_PATH, start_connect, methods=["GET"])
    app.add_api_route(CALLBACK_PATH, finish_connect, methods=["GET"])


def start_connect(ticket: str = "") -> Response:
    pending = _valid_pending(ticket)
    if pending is None:
        return _page("This Google reconnect link is missing, expired, or already used.", 403)
    if not credentials_path().is_file():
        return _page("Google client secrets are not on this server.", 503)
    flow = _flow()
    auth_kwargs: dict[str, Any] = {
        "access_type": "offline",
        "prompt": "consent",
        "state": pending["ticket"],
    }
    account = (get_setting(ACCOUNT_KEY) or "").strip()
    if account:
        auth_kwargs["login_hint"] = account
    url, _state = flow.authorization_url(**auth_kwargs)
    pending["code_verifier"] = flow.code_verifier
    _save_pending(pending)
    return RedirectResponse(url, status_code=302)


def finish_connect(request: Request) -> Response:
    params = request.query_params
    if params.get("error"):
        return _page("Google sign-in was cancelled or denied.", 400)
    pending = _valid_pending(params.get("state") or "")
    if pending is None:
        return _page("This Google reconnect link is missing, expired, or already used.", 403)
    code = (params.get("code") or "").strip()
    verifier = str(pending.get("code_verifier") or "")
    if not code or not verifier:
        return _page("Google sign-in did not finish. Open the Slack link and try again.", 400)
    try:
        creds = _exchange(code, pending["ticket"], verifier)
        email = _account_email(creds)
        _accept_account(email)
        _write_tokens(creds)
    except _ReconnectError as error:
        return _page(str(error), error.status)
    except Exception as error:
        log_error(f"Google reconnect failed: {error}")
        return _page("Google reconnect failed. Open the Slack link and try again.", 502)
    set_setting(ACCOUNT_KEY, email)
    set_setting(PENDING_KEY, "")
    log_info("Wrote new Google Calendar and Gmail tokens after reconnect")
    return _page("Google Calendar and Gmail are connected. You can close this tab.")


class _ReconnectError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _pending() -> Optional[dict[str, Any]]:
    raw = get_setting(PENDING_KEY)
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _save_pending(pending: dict[str, Any]) -> None:
    set_setting(PENDING_KEY, json.dumps(pending))


def _live_ticket() -> Optional[str]:
    pending = _pending()
    if pending is None:
        return None
    ticket = str(pending.get("ticket") or "")
    if not ticket or _expired(pending):
        return None
    return ticket


def _already_sent(ticket: str) -> bool:
    pending = _pending()
    return bool(pending and pending.get("ticket") == ticket and pending.get("sent"))


def _mint_ticket() -> str:
    ticket = secrets.token_urlsafe(32)
    _save_pending(
        {
            "ticket": ticket,
            "expires_at": (_now() + TICKET_TTL).isoformat(),
            "code_verifier": "",
            "sent": False,
        }
    )
    return ticket


def _expired(pending: dict[str, Any]) -> bool:
    try:
        expires = datetime.fromisoformat(str(pending.get("expires_at") or ""))
    except ValueError:
        return True
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return _now() >= expires


def _valid_pending(ticket: str) -> Optional[dict[str, Any]]:
    pending = _pending()
    if pending is None or _expired(pending):
        return None
    stored = str(pending.get("ticket") or "")
    if not ticket or not stored or len(ticket) != len(stored) or not hmac.compare_digest(ticket, stored):
        return None
    return pending


def _flow(state: Optional[str] = None, code_verifier: Optional[str] = None) -> Flow:
    kwargs: dict[str, Any] = {"redirect_uri": redirect_uri()}
    if state:
        kwargs["state"] = state
    if code_verifier:
        kwargs["code_verifier"] = code_verifier
        kwargs["autogenerate_code_verifier"] = False
    return Flow.from_client_secrets_file(str(credentials_path()), CONNECT_SCOPES, **kwargs)


def _exchange(code: str, state: str, verifier: str) -> Any:
    flow = _flow(state=state, code_verifier=verifier)
    flow.fetch_token(code=code)
    creds = flow.credentials
    if not getattr(creds, "refresh_token", None):
        raise _ReconnectError("Google did not return a refresh token. Open the Slack link and try again.")
    granted = set(getattr(creds, "granted_scopes", None) or getattr(creds, "scopes", None) or [])
    missing = [scope for scope in CONNECT_SCOPES if scope not in granted]
    if granted and missing:
        raise _ReconnectError("Google did not grant Calendar and Gmail access. Open the Slack link and try again.")
    return creds


def _account_email(creds: Any) -> str:
    profile = build("gmail", "v1", credentials=creds, cache_discovery=False).users().getProfile(userId="me").execute()
    email = str(profile.get("emailAddress") or "").strip()
    if not email:
        raise _ReconnectError("Google did not say which account signed in.", 502)
    return email


def _accept_account(email: str) -> None:
    known = (get_setting(ACCOUNT_KEY) or "").strip()
    if known and known.casefold() != email.casefold():
        raise _ReconnectError("Sign in with the Google account Centi already uses.", 403)


def _write_tokens(creds: Any) -> None:
    payload = creds.to_json()
    for path in (calendar_token_path(), gmail_token_path()):
        _replace_file(path, payload)


def _replace_file(path: Path, payload: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(path)


def _page(text: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(f"<p>{text}</p>", status_code=status)
