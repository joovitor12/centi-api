from datetime import date, datetime

from app.briefing import briefing_key, note_line
from app.clock import next_midnight
from app.delivery import Due, Message, delivered
from db.nudges import mark_chased, notes_to_chase


def compose_chase(rows: list[dict], today: date) -> str:
    return "\n".join(["Due:", *(note_line(row, today) for row in rows)])


def chase_nudges(now: datetime) -> list[Due]:
    """Notes due today that today's Briefing did not list. Before the Briefing is sent, it covers them."""
    today = now.date()
    if not delivered(briefing_key(today)):
        return []
    rows = notes_to_chase(today)
    if not rows:
        return []

    def chased() -> None:
        for row in rows:
            mark_chased(row["id"], today)

    ids = ",".join(sorted(row["id"] for row in rows))
    return [
        Due(
            key=f"chase:{today.isoformat()}:{ids}",
            compose=lambda: Message(compose_chase(rows, today)),
            expires_at=next_midnight(now),
            on_sent=chased,
        )
    ]
