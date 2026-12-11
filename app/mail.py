import json
from datetime import datetime, timedelta
from typing import Optional

from db.nudges import ZONE, get_setting, set_setting
from tools.gmail import build_gmail, gmail_connected

from agno.utils.log import log_error

MAIL_QUERY = "newer_than:1d in:inbox -category:promotions -category:social"


def _mail_paused(now: datetime) -> bool:
    raw = get_setting("mail_error_at")
    if not raw:
        return False
    try:
        failed = datetime.fromisoformat(raw)
    except ValueError:
        return False
    if failed.tzinfo is None:
        failed = failed.replace(tzinfo=ZONE)
    return now - failed < timedelta(minutes=30)


def recent_mail(now: Optional[datetime] = None, limit: int = 12) -> Optional[list[dict[str, str]]]:
    """Inbox mail from the last day, without promotions or social. None when Gmail is not connected."""
    moment = now or datetime.now(ZONE)
    if not gmail_connected() or _mail_paused(moment):
        return None
    try:
        raw = build_gmail(interactive=False).search_emails(query=MAIL_QUERY, count=limit)
        payload = json.loads(raw)
    except Exception as error:
        set_setting("mail_error_at", moment.isoformat(timespec="seconds"))
        log_error(f"Inbox lookup failed: {error}")
        return None
    if payload.get("error"):
        set_setting("mail_error_at", moment.isoformat(timespec="seconds"))
        log_error(f"Inbox lookup failed: {payload['error']}")
        return None
    set_setting("mail_error_at", "")
    messages = []
    for item in payload.get("emails") or []:
        messages.append(
            {
                "from": str(item.get("from") or "")[:120],
                "subject": str(item.get("subject") or "(no subject)")[:160],
                "snippet": " ".join(str(item.get("body") or "").split())[:180],
            }
        )
    return messages
