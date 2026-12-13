import json

import pytest

import app.digest
import app.newsletter
from app.delivery import deliver
from app.digest import inbox_nudges, newsletter_nudges
from db.nudges import add_theme
from tools.google_account import GoogleError
from tests.conftest import at

HEADLINES = {
    "Artificial intelligence": [
        {"title": "Labs ship new models", "source": "Example News", "link": "https://example.com/a"},
        {"title": "Regulators weigh AI rules — again", "source": "Daily Paper", "link": "https://example.com/b"},
    ],
    "Música brasileira": [],
}


@pytest.fixture(autouse=True)
def fake_world(monkeypatch):
    monkeypatch.setattr(app.newsletter, "headlines", lambda theme, limit: HEADLINES[theme][:limit])
    reply = json.dumps({"overview": "Models and rules dominate.", "summaries": ["New models.", "Rules again."]})
    monkeypatch.setattr(app.newsletter, "complete", lambda prompt, max_tokens: reply)


def test_each_theme_with_news_gets_its_own_pdf_once(sender):
    add_theme("Artificial intelligence")
    add_theme("Música brasileira")
    jobs = [newsletter_nudges]

    deliver(jobs, at(12, 7, 59), sender)
    assert sender.sent == []

    deliver(jobs, at(12, 8, 0), sender)
    deliver(jobs, at(12, 8, 1), sender)

    assert len(sender.sent) == 1
    message = sender.sent[0]
    assert message.text == "Artificial intelligence · 12 Dec"
    assert message.attachment.name == "artificial-intelligence-2026-12-12.pdf"
    assert message.attachment.data.startswith(b"%PDF")


def test_a_failed_upload_resends_the_same_pdf_without_rewriting_it(sender, monkeypatch):
    add_theme("Artificial intelligence")
    calls = []
    original = app.newsletter.write_newsletter

    def counting(*args):
        calls.append(1)
        return original(*args)

    monkeypatch.setattr(app.newsletter, "write_newsletter", counting)
    sender.failures = 1

    deliver([newsletter_nudges], at(12, 8, 0), sender)
    deliver([newsletter_nudges], at(12, 8, 1), sender)

    assert len(sender.sent) == 1
    assert calls == [1]


def test_a_newsletter_survives_an_unusable_model_reply(monkeypatch):
    monkeypatch.setattr(app.newsletter, "complete", lambda prompt, max_tokens: "sorry, no JSON")
    letter = app.newsletter.write_newsletter("Artificial intelligence", at(12, 8).date(), HEADLINES["Artificial intelligence"])

    assert letter.overview == ""
    assert [story.title for story in letter.stories] == ["Labs ship new models", "Regulators weigh AI rules — again"]
    assert app.newsletter.render_pdf(letter).startswith(b"%PDF")


def test_inbox_summary_is_a_chat_message_when_gmail_is_connected(sender, monkeypatch):
    monkeypatch.setattr(app.digest, "gmail_connected", lambda: True)
    monkeypatch.setattr(app.digest, "inbox_mail", lambda query: [])

    deliver([inbox_nudges], at(12, 8, 0), sender)

    assert sender.texts == ["*Inbox, Saturday, 12 Dec*\nNo new inbox mail."]
    assert sender.sent[0].attachment is None


def test_an_unreadable_inbox_is_retried_later(sender, monkeypatch):
    monkeypatch.setattr(app.digest, "gmail_connected", lambda: True)
    replies = [GoogleError("token expired"), []]

    def inbox_mail(query):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(app.digest, "inbox_mail", inbox_mail)

    deliver([inbox_nudges], at(12, 8, 0), sender)
    assert sender.sent == []
    deliver([inbox_nudges], at(12, 8, 1), sender)
    assert len(sender.sent) == 1
