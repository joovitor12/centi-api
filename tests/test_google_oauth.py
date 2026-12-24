import json
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

import app.google_oauth as oauth
import tools.google_account as google
from app.delivery import Message
from db.nudges import get_setting, set_setting
from tests.conftest import at

SCOPES = oauth.CONNECT_SCOPES
TOKEN = {
    "token": "access",
    "refresh_token": "refresh",
    "token_uri": "https://oauth2.googleapis.com/token",
    "client_id": "client",
    "client_secret": "secret",
    "scopes": SCOPES,
}


class FakeCreds:
    def __init__(self, refresh_token="refresh", scopes=None) -> None:
        self.refresh_token = refresh_token
        self.scopes = list(scopes or SCOPES)
        self.granted_scopes = list(self.scopes)

    def to_json(self) -> str:
        payload = dict(TOKEN)
        payload["refresh_token"] = self.refresh_token
        payload["scopes"] = self.scopes
        return json.dumps(payload)


class FakeFlow:
    def __init__(self, creds: FakeCreds | None = None) -> None:
        self.code_verifier = "verifier"
        self.credentials = creds or FakeCreds()
        self.fetched = None
        self.auth_kwargs = None

    def authorization_url(self, **kwargs):
        self.auth_kwargs = kwargs
        return "https://accounts.google.com/o/oauth2/auth?state=" + kwargs["state"], kwargs["state"]

    def fetch_token(self, code: str) -> None:
        self.fetched = code


class RecordingSlack:
    def __init__(self) -> None:
        self.sent: list[Message] = []

    def send(self, message: Message) -> None:
        self.sent.append(message)


@pytest.fixture
def secrets(tmp_path):
    directory = tmp_path / "google"
    directory.mkdir()
    (directory / "credentials.json").write_text(
        json.dumps(
            {
                "web": {
                    "client_id": "client",
                    "client_secret": "secret",
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "redirect_uris": ["https://centi-api-fcnk.onrender.com/google/callback"],
                }
            }
        ),
        encoding="utf-8",
    )
    return directory


@pytest.fixture
def client(monkeypatch, secrets):
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://centi-api-fcnk.onrender.com")
    app = FastAPI()
    oauth.attach_google_oauth(app)
    return TestClient(app)


@pytest.fixture
def slack(monkeypatch):
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://centi-api-fcnk.onrender.com")
    recorder = RecordingSlack()
    monkeypatch.setattr(oauth, "SlackDm", lambda: recorder)
    return recorder


def _pending_ticket() -> str:
    oauth.offer_reconnect_on_auth_failure(RuntimeError("Calendar authentication failed"))
    pending = json.loads(get_setting(oauth.PENDING_KEY) or "{}")
    return pending["ticket"]


def test_reconnect_link_is_unguessable_and_posted_once(slack):
    oauth.offer_reconnect_on_auth_failure(RuntimeError("invalid_grant"))
    oauth.offer_reconnect_on_auth_failure(RuntimeError("interactive OAuth"))

    assert len(slack.sent) == 1
    text = slack.sent[0].text
    ticket = json.loads(get_setting(oauth.PENDING_KEY))["ticket"]
    assert len(ticket) >= 32
    assert f"https://centi-api-fcnk.onrender.com/google/connect?ticket={ticket}" in text
    assert "refresh" not in text
    assert "token.json" not in text


def test_a_plain_calendar_error_does_not_post_a_reconnect_link(slack):
    oauth.offer_reconnect_on_auth_failure(RuntimeError("Calendar lookup returned an unreadable reply"))

    assert slack.sent == []
    assert get_setting(oauth.PENDING_KEY) is None


def test_start_without_a_live_ticket_is_rejected(client):
    assert client.get("/google/connect").status_code == 403
    assert client.get("/google/connect", params={"ticket": "nope"}).status_code == 403


def test_start_redirects_to_google_with_offline_consent(client, slack, monkeypatch, secrets):
    flow = FakeFlow()
    monkeypatch.setattr(oauth, "_flow", lambda state=None, code_verifier=None: flow)
    ticket = _pending_ticket()

    response = client.get("/google/connect", params={"ticket": ticket}, follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"].startswith("https://accounts.google.com/")
    assert flow.auth_kwargs["access_type"] == "offline"
    assert flow.auth_kwargs["prompt"] == "consent"
    assert flow.auth_kwargs["state"] == ticket
    saved = json.loads(get_setting(oauth.PENDING_KEY))
    assert saved["code_verifier"] == "verifier"


def test_expired_ticket_cannot_start_or_finish(client, slack, monkeypatch):
    ticket = _pending_ticket()
    pending = json.loads(get_setting(oauth.PENDING_KEY))
    pending["expires_at"] = (oauth._now() - timedelta(minutes=1)).isoformat()
    pending["code_verifier"] = "verifier"
    set_setting(oauth.PENDING_KEY, json.dumps(pending))

    assert client.get("/google/connect", params={"ticket": ticket}).status_code == 403
    assert client.get("/google/callback", params={"state": ticket, "code": "abc"}).status_code == 403


def test_callback_writes_both_token_files(client, slack, monkeypatch, secrets):
    flow = FakeFlow()
    monkeypatch.setattr(oauth, "_flow", lambda state=None, code_verifier=None: flow)
    monkeypatch.setattr(oauth, "_account_email", lambda creds: "owner@example.com")
    ticket = _pending_ticket()
    client.get("/google/connect", params={"ticket": ticket}, follow_redirects=False)

    response = client.get("/google/callback", params={"state": ticket, "code": "abc"})

    assert response.status_code == 200
    calendar = json.loads((secrets / "token.json").read_text())
    gmail = json.loads((secrets / "gmail_token.json").read_text())
    assert calendar["refresh_token"] == "refresh"
    assert gmail["refresh_token"] == "refresh"
    assert set(calendar["scopes"]) == set(SCOPES)
    assert get_setting(oauth.ACCOUNT_KEY) == "owner@example.com"
    assert not get_setting(oauth.PENDING_KEY)
    assert "refresh" not in response.text


def test_callback_rejects_a_different_google_account(client, slack, monkeypatch, secrets):
    set_setting(oauth.ACCOUNT_KEY, "owner@example.com")
    flow = FakeFlow()
    monkeypatch.setattr(oauth, "_flow", lambda state=None, code_verifier=None: flow)
    monkeypatch.setattr(oauth, "_account_email", lambda creds: "other@example.com")
    ticket = _pending_ticket()
    client.get("/google/connect", params={"ticket": ticket}, follow_redirects=False)

    response = client.get("/google/callback", params={"state": ticket, "code": "abc"})

    assert response.status_code == 403
    assert not (secrets / "token.json").exists()
    assert not (secrets / "gmail_token.json").exists()


def test_callback_requires_a_refresh_token(client, slack, monkeypatch, secrets):
    flow = FakeFlow(FakeCreds(refresh_token=None))
    monkeypatch.setattr(oauth, "_flow", lambda state=None, code_verifier=None: flow)
    ticket = _pending_ticket()
    client.get("/google/connect", params={"ticket": ticket}, follow_redirects=False)

    response = client.get("/google/callback", params={"state": ticket, "code": "abc"})

    assert response.status_code == 400
    assert not (secrets / "token.json").exists()


def test_calendar_auth_failure_posts_the_reconnect_link(monkeypatch, slack):
    class BrokenCalendar:
        def list_events(self, limit, start_date, end_date):
            raise RuntimeError(
                "Google credentials require interactive OAuth but interactive login is disabled (interactive=False)."
            )

    monkeypatch.setattr(google, "build_calendar", lambda interactive: BrokenCalendar())

    with pytest.raises(google.GoogleError):
        google.calendar_events(at(12, 0), at(13, 0))

    assert len(slack.sent) == 1
    query = parse_qs(urlparse(slack.sent[0].text.split()[-1]).query)
    assert query["ticket"][0]
