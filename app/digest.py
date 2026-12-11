from datetime import datetime, timedelta
from os import getenv
from typing import Optional

from app.headlines import headline_lines, headlines
from app.mail import gmail_connected, recent_mail
from app.slack_dm import post_dm
from db.nudges import get_setting, list_interests, set_setting
from tools.digest import digest_at

from agno.utils.log import log_error

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _model_name() -> str:
    model = getenv("CENTI_MODEL", "openrouter:gpt-5.5")
    if model.startswith("openrouter:"):
        return model.split(":", 1)[1]
    return model


def _complete(prompt: str) -> str:
    from openai import OpenAI

    client = OpenAI(api_key=getenv("OPENROUTER_API_KEY"), base_url="https://openrouter.ai/api/v1")
    response = client.chat.completions.create(
        model=_model_name(),
        messages=[{"role": "user", "content": prompt}],
        max_tokens=700,
    )
    return (response.choices[0].message.content or "").strip()


def _blurb(topic: str, items: list[dict[str, str]]) -> str:
    if not items:
        return "Nothing new today."
    packed = "\n".join(f"- {item['title']}" for item in items)
    prompt = (
        "Write two short sentences in English about this subject, using only these headlines. "
        "Do not invent facts, numbers, or names that are not in them. Do not use a list.\n\n"
        f"Subject: {topic}\n{packed}"
    )
    try:
        return _complete(prompt)
    except Exception as error:
        log_error(f"Newsletter summary failed for {topic}: {error}")
        return ""


def _news(topics: list[str]) -> str:
    blocks = []
    for topic in topics:
        try:
            items = headlines(topic)
        except Exception as error:
            log_error(f"Headlines failed for {topic}: {error}")
            continue
        blurb = _blurb(topic, items)
        lines = [f"*{topic}*"]
        if blurb:
            lines.append(blurb)
        story_lines = headline_lines(items)
        if story_lines:
            lines.append(story_lines)
        elif not blurb:
            lines.append("Nothing new today.")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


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
        summary = _complete(prompt)
    except Exception as error:
        log_error(f"Inbox summary failed: {error}")
        summary = ""
    if summary:
        return summary
    return "\n".join(f"• {item['from']}: {item['subject']}" for item in messages)


def _mail() -> str:
    if not gmail_connected():
        return ""
    messages = recent_mail()
    if messages is None:
        return ""
    return "*Inbox*\n" + _mail_summary(messages)


def compose_digest(now: datetime) -> Optional[str]:
    sections = []
    news = _news(list_interests())
    if news:
        sections.append(news)
    mail = _mail()
    if mail:
        sections.append(mail)
    if not sections:
        return None
    weekday = WEEKDAYS[now.weekday()]
    heading = f"For you, {weekday}, {now.day} {MONTHS[now.month - 1]}"
    return heading + "\n\n" + "\n\n".join(sections)


def deliver_digest(now: datetime) -> None:
    hour, minute = (int(part) for part in digest_at().split(":"))
    scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now < scheduled:
        return
    today = now.date().isoformat()
    if get_setting("last_digest_on") == today:
        return
    if not list_interests() and not gmail_connected():
        return
    retry_after = get_setting("digest_retry_after")
    if retry_after and now.isoformat(timespec="seconds") < retry_after:
        return
    try:
        text = compose_digest(now)
    except Exception as error:
        log_error(f"Digest failed: {error}")
        return
    if not text:
        later = (now + timedelta(minutes=15)).replace(microsecond=0)
        set_setting("digest_retry_after", later.isoformat(timespec="seconds"))
        return
    try:
        post_dm(text)
    except Exception as error:
        log_error(f"Failed to send digest: {error}")
        return
    set_setting("last_digest_on", today)
    set_setting("digest_retry_after", "")
