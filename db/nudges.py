import sqlite3
import threading
from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

from db.session import data_dir

ZONE = ZoneInfo("America/Sao_Paulo")
DEFAULT_BRIEFING_AT = "08:00"

_init_lock = threading.Lock()
_ready = False


def _connect() -> sqlite3.Connection:
    connection = sqlite3.connect(data_dir() / "nudges.db", timeout=10)
    connection.row_factory = sqlite3.Row
    _ensure(connection)
    return connection


def _ensure(connection: sqlite3.Connection) -> None:
    global _ready
    if _ready:
        return
    with _init_lock:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS reminders (
                id TEXT PRIMARY KEY,
                message TEXT NOT NULL,
                due_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                sent_at TEXT,
                status TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS notes (
                id TEXT PRIMARY KEY,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL,
                done_at TEXT,
                status TEXT NOT NULL,
                due_on TEXT,
                last_chased_on TEXT
            );
            CREATE TABLE IF NOT EXISTS meeting_preps (
                event_key TEXT PRIMARY KEY,
                sent_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS interests (
                topic TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            );
            """
        )
        connection.execute("UPDATE reminders SET status = 'pending' WHERE status = 'sending'")
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(notes)").fetchall()}
        if "due_on" not in columns:
            connection.execute("ALTER TABLE notes ADD COLUMN due_on TEXT")
        if "last_chased_on" not in columns:
            connection.execute("ALTER TABLE notes ADD COLUMN last_chased_on TEXT")
        connection.commit()
        _ready = True


def _now() -> datetime:
    return datetime.now(ZONE)


def add_reminder(reminder_id: str, message: str, due_at: datetime) -> None:
    with _connect() as connection:
        connection.execute(
            "INSERT INTO reminders (id, message, due_at, created_at, status) VALUES (?, ?, ?, ?, 'pending')",
            (reminder_id, message, due_at.isoformat(timespec="seconds"), _now().isoformat(timespec="seconds")),
        )


def pending_reminders() -> list[dict[str, Any]]:
    with _connect() as connection:
        rows = connection.execute(
            "SELECT id, message, due_at FROM reminders WHERE status = 'pending' ORDER BY due_at"
        ).fetchall()
    return [dict(row) for row in rows]


def claim_due(now: datetime) -> list[dict[str, Any]]:
    stamp = now.isoformat(timespec="seconds")
    with _connect() as connection:
        connection.execute(
            "UPDATE reminders SET status = 'sending' WHERE status = 'pending' AND due_at <= ?",
            (stamp,),
        )
        rows = connection.execute(
            "SELECT id, message, due_at FROM reminders WHERE status = 'sending' ORDER BY due_at"
        ).fetchall()
    return [dict(row) for row in rows]


def mark_sent(reminder_id: str) -> None:
    with _connect() as connection:
        connection.execute(
            "UPDATE reminders SET status = 'sent', sent_at = ? WHERE id = ?",
            (_now().isoformat(timespec="seconds"), reminder_id),
        )


def release(reminder_id: str) -> None:
    with _connect() as connection:
        connection.execute(
            "UPDATE reminders SET status = 'pending' WHERE id = ? AND status = 'sending'",
            (reminder_id,),
        )


def cancel_reminder(reminder_id: str) -> bool:
    with _connect() as connection:
        cursor = connection.execute(
            "UPDATE reminders SET status = 'cancelled' WHERE id = ? AND status = 'pending'",
            (reminder_id,),
        )
        return cursor.rowcount == 1


def add_note(note_id: str, text: str, due_on: Optional[str] = None) -> None:
    with _connect() as connection:
        connection.execute(
            "INSERT INTO notes (id, text, created_at, status, due_on) VALUES (?, ?, ?, 'open', ?)",
            (note_id, text, _now().isoformat(timespec="seconds"), due_on),
        )


def open_notes() -> list[dict[str, Any]]:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT id, text, created_at, due_on FROM notes
            WHERE status = 'open'
            ORDER BY CASE WHEN due_on IS NULL THEN 1 ELSE 0 END, due_on, created_at
            """
        ).fetchall()
    return [dict(row) for row in rows]


def notes_to_chase(today) -> list[dict[str, Any]]:
    stamp = today.isoformat()
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT id, text, due_on FROM notes
            WHERE status = 'open' AND due_on IS NOT NULL AND due_on <= ?
              AND (last_chased_on IS NULL OR last_chased_on < ?)
            ORDER BY due_on, created_at
            """,
            (stamp, stamp),
        ).fetchall()
    return [dict(row) for row in rows]


def mark_chased(note_id: str, today) -> None:
    with _connect() as connection:
        connection.execute(
            "UPDATE notes SET last_chased_on = ? WHERE id = ? AND status = 'open'",
            (today.isoformat(), note_id),
        )


def complete_note(note_id: str) -> bool:
    with _connect() as connection:
        cursor = connection.execute(
            "UPDATE notes SET status = 'done', done_at = ? WHERE id = ? AND status = 'open'",
            (_now().isoformat(timespec="seconds"), note_id),
        )
        return cursor.rowcount == 1


def prep_already_sent(event_key: str) -> bool:
    with _connect() as connection:
        row = connection.execute("SELECT 1 FROM meeting_preps WHERE event_key = ?", (event_key,)).fetchone()
    return row is not None


def mark_prep_sent(event_key: str) -> None:
    with _connect() as connection:
        connection.execute(
            "INSERT INTO meeting_preps (event_key, sent_at) VALUES (?, ?) ON CONFLICT(event_key) DO NOTHING",
            (event_key, _now().isoformat(timespec="seconds")),
        )


def list_interests() -> list[str]:
    with _connect() as connection:
        rows = connection.execute("SELECT topic FROM interests ORDER BY created_at").fetchall()
    return [str(row["topic"]) for row in rows]


def add_interest(topic: str) -> bool:
    folded = topic.casefold()
    with _connect() as connection:
        existing = connection.execute("SELECT topic FROM interests").fetchall()
        if any(str(row["topic"]).casefold() == folded for row in existing):
            return False
        connection.execute(
            "INSERT INTO interests (topic, created_at) VALUES (?, ?)",
            (topic, _now().isoformat(timespec="seconds")),
        )
    return True


def remove_interest(topic: str) -> bool:
    folded = topic.casefold()
    with _connect() as connection:
        rows = connection.execute("SELECT topic FROM interests").fetchall()
        match = next((str(row["topic"]) for row in rows if str(row["topic"]).casefold() == folded), None)
        if match is None:
            partial = [str(row["topic"]) for row in rows if folded in str(row["topic"]).casefold()]
            if len(partial) != 1:
                return False
            match = partial[0]
        cursor = connection.execute("DELETE FROM interests WHERE topic = ?", (match,))
        return cursor.rowcount == 1


def get_setting(key: str) -> Optional[str]:
    with _connect() as connection:
        row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return None if row is None else str(row["value"])


def set_setting(key: str, value: str) -> None:
    with _connect() as connection:
        connection.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
