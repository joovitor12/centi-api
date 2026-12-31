import json

import tools.email as email
import tools.google_account as google


def _token(tmp_path, scopes):
    path = tmp_path / "google" / "gmail_token.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"token": "access", "scopes": scopes}), encoding="utf-8")
    return path


def test_send_without_confirm_does_not_send(monkeypatch, tmp_path):
    _token(tmp_path, [google.GMAIL_READ_SCOPE, google.GMAIL_COMPOSE_SCOPE])
    sent = []
    monkeypatch.setattr(email, "send_gmail", lambda draft: sent.append(draft) or {"id": "m1"})
    tools = email.EmailTools()

    drafted = json.loads(tools.draft_email("ana@example.com", "Hello", "See you Friday."))
    refused = json.loads(tools.send_pending_email())
    still = json.loads(tools.send_pending_email(confirmed=False))

    assert drafted["body"] == "See you Friday."
    assert drafted["sent"] is False
    assert refused["sent"] is False
    assert still["sent"] is False
    assert sent == []
    assert email.pending_draft()["body"] == "See you Friday."


def test_confirm_sends_the_saved_draft_and_an_edit_replaces_it(monkeypatch, tmp_path):
    _token(tmp_path, [google.GMAIL_READ_SCOPE, google.GMAIL_COMPOSE_SCOPE])
    sent = []
    monkeypatch.setattr(email, "send_gmail", lambda draft: sent.append(dict(draft)) or {"id": "m1"})
    tools = email.EmailTools()

    tools.draft_email("ana@example.com", "Hello", "See you Friday.")
    tools.draft_email("ana@example.com", "Hello", "See you Monday.")
    result = json.loads(tools.send_pending_email(confirmed=True))

    assert result["sent"] is True
    assert result["body"] == "See you Monday."
    assert sent == [
        {
            "to": "ana@example.com",
            "subject": "Hello",
            "body": "See you Monday.",
            "thread_id": "",
            "message_id": "",
        }
    ]
    assert email.pending_draft() is None


def test_readonly_gmail_token_asks_to_reconnect(tmp_path):
    _token(tmp_path, [google.GMAIL_READ_SCOPE])
    tools = email.EmailTools()

    drafted = json.loads(tools.draft_email("ana@example.com", "Hello", "See you Friday."))
    sent = json.loads(tools.send_pending_email(confirmed=True))

    assert "read-only" in drafted["error"]
    assert "Reconnect Google" in drafted["error"]
    assert drafted["sent"] is False
    assert sent["sent"] is False
    assert "Reconnect Google" in sent["error"]


def test_missing_gmail_says_it_is_not_connected():
    tools = email.EmailTools()

    drafted = json.loads(tools.draft_email("ana@example.com", "Hello", "See you Friday."))

    assert drafted["sent"] is False
    assert "not connected" in drafted["error"]
