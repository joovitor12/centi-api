import asyncio
from contextlib import asynccontextmanager
from datetime import datetime

from app.briefing import compose_briefing
from app.digest import deliver_digest
from app.meeting_prep import deliver_preps
from app.note_chase import deliver_chases
from app.slack_dm import post_dm
from db.nudges import ZONE, claim_due, get_setting, mark_sent, release, set_setting
from tools.nudges import briefing_at

from agno.utils.log import log_error

POLL_SECONDS = 20


def deliver_due(now: datetime) -> None:
    for reminder in claim_due(now):
        try:
            post_dm(f"Reminder: {reminder['message']}")
        except Exception as error:
            release(reminder["id"])
            log_error(f"Failed to send reminder {reminder['id']}: {error}")
            continue
        mark_sent(reminder["id"])


def deliver_briefing(now: datetime) -> None:
    hour, minute = (int(part) for part in briefing_at().split(":"))
    scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now < scheduled:
        return
    today = now.date().isoformat()
    if get_setting("last_briefing_on") == today:
        return
    post_dm(compose_briefing(now))
    set_setting("last_briefing_on", today)


def tick() -> None:
    now = datetime.now(ZONE)
    deliver_due(now)
    deliver_briefing(now)
    deliver_chases(now)
    deliver_preps(now)
    deliver_digest(now)


async def nudge_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception as error:
            log_error(f"Nudge loop failed: {error}")
        await asyncio.sleep(POLL_SECONDS)


@asynccontextmanager
async def nudge_lifespan(app):
    task = asyncio.create_task(nudge_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
