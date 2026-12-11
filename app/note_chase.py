from datetime import date, datetime

from app.slack_dm import post_dm
from db.nudges import mark_chased, notes_to_chase
from tools.nudges import briefing_at

from agno.utils.log import log_error


def compose_chase(rows: list[dict], today: date) -> str:
    lines = ["Due:"]
    for row in rows:
        due = date.fromisoformat(row["due_on"])
        if due == today:
            lines.append(f"• {row['text']}")
        else:
            lines.append(f"• {row['text']} (since {due.day} {due.strftime('%b')})")
    return "\n".join(lines)


def deliver_chases(now: datetime) -> None:
    hour, minute = (int(part) for part in briefing_at().split(":"))
    scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now < scheduled:
        return
    due = notes_to_chase(now.date())
    if not due:
        return
    try:
        post_dm(compose_chase(due, now.date()))
    except Exception as error:
        log_error(f"Failed to send note chase: {error}")
        return
    for row in due:
        mark_chased(row["id"], now.date())
