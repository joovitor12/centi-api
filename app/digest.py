"""What goes out at digest time: one Newsletter per Theme and the Inbox summary."""

from datetime import date, datetime

from app.clock import at_clock, heading_date, next_midnight
from app.delivery import Due, Message
from app.llm import complete
from app.newsletter import compose_newsletter
from db.nudges import list_themes
from tools.digest import digest_at
from tools.google_account import gmail_connected, inbox_mail

from agno.utils.log import log_error

MAIL_QUERY = "newer_than:1d in:inbox -category:promotions -category:social"


def newsletter_key(theme: str, day: date) -> str:
    return f"newsletter:{day.isoformat()}:{theme.casefold()}"


def _mail_summary(messages: list[dict[str, str]]) -> str:
    if not messages:
        return "No new inbox mail."
    packed = "\n\n".join(
        f"From: {item['from']}\nSubject: {item['subject']}\nSnippet: {item['snippet']}" for item in messages
    )
    prompt = (
        "Summarize these emails in English, in at most 6 bullets. "
        "Each bullet starts with • and says who wrote, the subject, and whether it looks like it needs a reply or is only informational. "
        "Do not invent anything beyond what is written.\n\n"
        f"{packed}"
    )
    try:
        summary = complete(prompt)
    except Exception as error:
        log_error(f"Inbox summary failed: {error}")
        summary = ""
    if summary:
        return summary
    return "\n".join(f"• {item['from']}: {item['subject']}" for item in messages)


def compose_inbox_summary(now: datetime) -> Message:
    messages = inbox_mail(MAIL_QUERY)
    return Message(f"*Inbox, {heading_date(now.date())}*\n{_mail_summary(messages)}")


def newsletter_nudges(now: datetime) -> list[Due]:
    if now < at_clock(now, digest_at()):
        return []
    day = now.date()
    return [
        Due(
            key=newsletter_key(theme, day),
            compose=lambda theme=theme: compose_newsletter(theme, day),
            expires_at=next_midnight(now),
        )
        for theme in list_themes()
    ]


def inbox_nudges(now: datetime) -> list[Due]:
    if now < at_clock(now, digest_at()) or not gmail_connected():
        return []
    return [
        Due(
            key=f"inbox:{now.date().isoformat()}",
            compose=lambda: compose_inbox_summary(now),
            expires_at=next_midnight(now),
        )
    ]
