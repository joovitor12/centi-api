"""Deliver each Nudge once, retrying failures with backoff until the Nudge expires."""

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Iterable, Optional, Protocol

from db.nudges import connect

from agno.utils.log import log_error, log_warning

BACKOFF = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15))


@dataclass(frozen=True)
class Attachment:
    name: str
    title: str
    data: bytes


@dataclass(frozen=True)
class Message:
    text: str
    attachment: Optional[Attachment] = None


@dataclass(frozen=True)
class Due:
    """A Nudge that should go out now.

    The key names one delivery: a key that was sent, skipped or expired is never sent again.
    compose is only called while nothing is stored for the key yet; returning None skips the Nudge.
    on_sent runs once, after the message is sent.
    """

    key: str
    compose: Callable[[], Optional[Message]]
    expires_at: Optional[datetime] = None
    on_sent: Optional[Callable[[], None]] = None


class Sender(Protocol):
    def send(self, message: Message) -> None: ...


Job = Callable[[datetime], Iterable[Due]]


def deliver(jobs: Iterable[Job], now: datetime, sender: Sender) -> None:
    """One pass: every job says what is due, and each Nudge is delivered on its own, so one failure blocks nothing else."""
    _expire_stale(now)
    for job in jobs:
        try:
            dues = list(job(now))
        except Exception as error:
            log_error(f"Nudge job {getattr(job, '__name__', job)} failed: {error}")
            continue
        for due in dues:
            try:
                _deliver_one(due, now, sender)
            except Exception as error:
                log_error(f"Nudge {due.key} failed: {error}")


def delivered(key: str) -> bool:
    with connect() as connection:
        row = connection.execute("SELECT status FROM deliveries WHERE key = ?", (key,)).fetchone()
    return row is not None and row["status"] == "sent"


def _deliver_one(due: Due, now: datetime, sender: Sender) -> None:
    row = _row(due.key)
    if row is not None and row["status"] != "waiting":
        return
    if due.expires_at is not None and now >= due.expires_at:
        _finish(due.key, "expired", now)
        if row is not None:
            log_warning(f"Nudge {due.key} expired before it could be sent")
        return
    if row is not None and row["retry_at"] and now < datetime.fromisoformat(row["retry_at"]):
        return

    message = _stored_message(row)
    if message is None:
        try:
            message = due.compose()
        except Exception as error:
            _fail(due, row, now, f"compose failed: {error}")
            return
        if message is None:
            _finish(due.key, "skipped", now)
            return
        _store(due, message, now)
        row = _row(due.key)

    try:
        sender.send(message)
    except Exception as error:
        _fail(due, row, now, f"send failed: {error}")
        return
    _finish(due.key, "sent", now)
    if due.on_sent is not None:
        due.on_sent()


def _row(key: str) -> Optional[sqlite3.Row]:
    with connect() as connection:
        return connection.execute("SELECT * FROM deliveries WHERE key = ?", (key,)).fetchone()


def _stored_message(row: Optional[sqlite3.Row]) -> Optional[Message]:
    if row is None or row["text"] is None:
        return None
    attachment = None
    if row["file_data"] is not None:
        attachment = Attachment(name=row["file_name"], title=row["file_title"], data=bytes(row["file_data"]))
    return Message(text=row["text"], attachment=attachment)


def _stamp(moment: Optional[datetime]) -> Optional[str]:
    return None if moment is None else moment.isoformat(timespec="seconds")


def _store(due: Due, message: Message, now: datetime) -> None:
    file = message.attachment
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO deliveries (key, status, text, file_name, file_title, file_data, expires_at, updated_at)
            VALUES (?, 'waiting', ?, ?, ?, ?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                text = excluded.text, file_name = excluded.file_name, file_title = excluded.file_title,
                file_data = excluded.file_data, expires_at = excluded.expires_at, updated_at = excluded.updated_at
            """,
            (
                due.key,
                message.text,
                file.name if file else None,
                file.title if file else None,
                file.data if file else None,
                _stamp(due.expires_at),
                _stamp(now),
            ),
        )


def _fail(due: Due, row: Optional[sqlite3.Row], now: datetime, reason: str) -> None:
    attempts = (row["attempts"] if row is not None else 0) + 1
    retry_at = now + BACKOFF[min(attempts, len(BACKOFF)) - 1]
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO deliveries (key, status, expires_at, attempts, retry_at, updated_at)
            VALUES (?, 'waiting', ?, ?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                attempts = excluded.attempts, retry_at = excluded.retry_at,
                expires_at = excluded.expires_at, updated_at = excluded.updated_at
            """,
            (due.key, _stamp(due.expires_at), attempts, _stamp(retry_at), _stamp(now)),
        )
    log_error(f"Nudge {due.key} {reason}; retrying at {retry_at:%H:%M}")


def _finish(key: str, status: str, now: datetime) -> None:
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO deliveries (key, status, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                status = excluded.status, file_data = NULL, retry_at = NULL, updated_at = excluded.updated_at
            """,
            (key, status, _stamp(now)),
        )


def _expire_stale(now: datetime) -> None:
    """Drop waiting Nudges whose job no longer asks for them, such as yesterday's Briefing."""
    with connect() as connection:
        rows = connection.execute(
            "SELECT key, expires_at FROM deliveries WHERE status = 'waiting' AND expires_at IS NOT NULL"
        ).fetchall()
    for row in rows:
        if now >= datetime.fromisoformat(row["expires_at"]):
            _finish(row["key"], "expired", now)
            log_warning(f"Nudge {row['key']} expired before it could be sent")
