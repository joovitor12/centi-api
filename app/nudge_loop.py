import asyncio
from contextlib import asynccontextmanager
from datetime import datetime

from app.briefing import briefing_nudges
from app.clock import ZONE
from app.delivery import Due, Message, deliver
from app.digest import inbox_nudges, newsletter_nudges
from app.evening import evening_nudges
from app.jobs import job_nudges
from app.meeting_notes import notes_nudges
from app.meeting_prep import prep_nudges
from app.note_chase import chase_nudges
from app.slack_dm import SlackDm
from app.tracing import flush_tracing
from db.nudges import due_reminders, mark_sent

from agno.utils.log import log_error

POLL_SECONDS = 20


def reminder_nudges(now: datetime) -> list[Due]:
    return [
        Due(
            key=f"reminder:{row['id']}",
            compose=lambda row=row: Message(f"Reminder: {row['message']}"),
            on_sent=lambda row=row: mark_sent(row["id"]),
        )
        for row in due_reminders(now)
    ]


JOBS = (
    reminder_nudges,
    briefing_nudges,
    chase_nudges,
    evening_nudges,
    prep_nudges,
    notes_nudges,
    newsletter_nudges,
    inbox_nudges,
    job_nudges,
)


def tick() -> None:
    deliver(JOBS, datetime.now(ZONE), SlackDm())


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
        flush_tracing()
