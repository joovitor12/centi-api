import json
from datetime import datetime

import pytest

import tools.google_account as google
from app.clock import ZONE
from tests.conftest import at


class FakeCalendar:
    def __init__(self, reply: str) -> None:
        self.reply = reply

    def list_events(self, limit, start_date, end_date):
        return self.reply


def test_calendar_events_returns_plain_events(monkeypatch):
    reply = json.dumps({"events": [{"id": "1", "summary": "Standup"}, "junk"]})
    monkeypatch.setattr(google, "build_calendar", lambda interactive: FakeCalendar(reply))

    assert google.calendar_events(at(12, 0), at(13, 0)) == [{"id": "1", "summary": "Standup"}]


@pytest.mark.parametrize("reply", [json.dumps({"error": "invalid_grant"}), "not json"])
def test_calendar_failures_raise_google_error(monkeypatch, reply):
    monkeypatch.setattr(google, "build_calendar", lambda interactive: FakeCalendar(reply))

    with pytest.raises(google.GoogleError):
        google.calendar_events(at(12, 0), at(13, 0))


def test_event_time_reads_naive_times_in_the_home_zone():
    event = {"start": {"dateTime": "2026-12-12T10:00:00"}, "end": {"date": "2026-12-12"}}

    assert google.event_time(event) == datetime(2026, 12, 12, 10, 0, tzinfo=ZONE)
    assert google.event_time(event, "end") is None


def test_seed_from_env_writes_where_the_tools_read_and_never_overwrites(monkeypatch, tmp_path):
    custom = tmp_path / "custom" / "token.json"
    monkeypatch.setenv("GOOGLE_TOKEN_PATH", str(custom))
    monkeypatch.setenv("GOOGLE_TOKEN_JSON", '{"token": "new"}')
    monkeypatch.setenv("GMAIL_TOKEN_JSON", '{"token": "gmail"}')

    google.seed_from_env()
    assert custom.read_text() == '{"token": "new"}'
    assert google.gmail_connected()

    monkeypatch.setenv("GOOGLE_TOKEN_JSON", '{"token": "newer"}')
    google.seed_from_env()
    assert custom.read_text() == '{"token": "new"}'


def test_reconnect_scopes_cover_calendar_and_gmail():
    from app.google_oauth import CONNECT_SCOPES

    assert CONNECT_SCOPES == [
        "https://www.googleapis.com/auth/calendar.readonly",
        "https://www.googleapis.com/auth/calendar",
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.compose",
    ]


def test_inbox_reads_stay_on_readonly_gmail_scope():
    tools = google.build_gmail(interactive=False)
    assert tools.scopes == [google.GMAIL_READ_SCOPE]
    assert "send_email" not in tools.functions
    assert "send_email_reply" not in tools.functions
    assert "apply_label" not in tools.functions
    assert "trash_message" not in tools.functions
