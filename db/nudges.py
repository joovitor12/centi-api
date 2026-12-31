import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from app.clock import ZONE
from db.session import data_dir

MAX_THEMES = 5

_init_lock = threading.Lock()
_ready: set[Path] = set()


class NoMatch(LookupError):
    """Nothing, or more than one thing, matches what the user named. candidates holds the ambiguous matches."""

    def __init__(self, message: str, candidates: Optional[list[dict[str, Any]]] = None) -> None:
        super().__init__(message)
        self.candidates = candidates or []


class ThemeLimitReached(ValueError):
    pass


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """A connection that commits on success, rolls back on error, and always closes."""
    path = data_dir() / "nudges.db"
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        _ensure(connection, path)
        with connection:
            yield connection
    finally:
        connection.close()


def _one_match(rows: list[sqlite3.Row], named: str, text: Callable[[sqlite3.Row], str]) -> sqlite3.Row:
    """An exact match ignoring case wins; otherwise the name must be part of exactly one row."""
    folded = named.casefold()
    exact = [row for row in rows if text(row).casefold() == folded]
    if exact:
        return exact[0]
    partial = [row for row in rows if folded in text(row).casefold()]
    if len(partial) == 1:
        return partial[0]
    if partial:
        raise NoMatch(f"More than one matches {named}.", [dict(row) for row in partial])
    raise NoMatch(f"Nothing matches {named}.")



def _ensure(connection: sqlite3.Connection, path: Path) -> None:
    if path in _ready:
        return
    with _init_lock:
        if path in _ready:
            return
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
            CREATE TABLE IF NOT EXISTS themes (
                name TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS deliveries (
                key TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                text TEXT,
                file_name TEXT,
                file_title TEXT,
                file_data BLOB,
                expires_at TEXT,
                attempts INTEGER NOT NULL DEFAULT 0,
                retry_at TEXT,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS seen_jobs (
                id TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                sent_at TEXT NOT NULL
            );
            """
        )
        connection.execute("UPDATE reminders SET status = 'pending' WHERE status = 'sending'")
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(notes)").fetchall()}
        if "due_on" not in columns:
            connection.execute("ALTER TABLE notes ADD COLUMN due_on TEXT")
        if "last_chased_on" not in columns:
            connection.execute("ALTER TABLE notes ADD COLUMN last_chased_on TEXT")
        tables = {row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "interests" in tables:
            connection.execute("INSERT OR IGNORE INTO themes (name, created_at) SELECT topic, created_at FROM interests")
            connection.execute("DROP TABLE interests")
        _migrate_sent_records(connection, tables)
        connection.commit()
        _ready.add(path)


def _migrate_sent_records(connection: sqlite3.Connection, tables: set[str]) -> None:
    """Carry the old per-job "already sent" records into the delivery log."""
    stamp = _now().isoformat(timespec="seconds")
    if "meeting_preps" in tables:
        connection.execute(
            "INSERT OR IGNORE INTO deliveries (key, status, updated_at) "
            "SELECT 'prep:' || event_key, 'sent', sent_at FROM meeting_preps"
        )
        connection.execute("DROP TABLE meeting_preps")
    row = connection.execute("SELECT value FROM settings WHERE key = 'last_briefing_on'").fetchone()
    if row and row["value"]:
        connection.execute(
            "INSERT OR IGNORE INTO deliveries (key, status, updated_at) VALUES (?, 'sent', ?)",
            (f"briefing:{row['value']}", stamp),
        )
    row = connection.execute("SELECT value FROM settings WHERE key = 'last_digest_on'").fetchone()
    if row and row["value"]:
        day = row["value"]
        themes = [str(theme["name"]) for theme in connection.execute("SELECT name FROM themes")]
        keys = [f"inbox:{day}", *(f"newsletter:{day}:{theme.casefold()}" for theme in themes)]
        connection.executemany(
            "INSERT OR IGNORE INTO deliveries (key, status, updated_at) VALUES (?, 'sent', ?)",
            [(key, stamp) for key in keys],
        )
    connection.execute(
        "DELETE FROM settings WHERE key IN ('last_briefing_on', 'last_digest_on', 'digest_retry_after', 'mail_error_at')"
    )


def _now() -> datetime:
    return datetime.now(ZONE)


def add_reminder(reminder_id: str, message: str, due_at: datetime) -> None:
    with connect() as connection:
        connection.execute(
            "INSERT INTO reminders (id, message, due_at, created_at, status) VALUES (?, ?, ?, ?, 'pending')",
            (reminder_id, message, due_at.isoformat(timespec="seconds"), _now().isoformat(timespec="seconds")),
        )


def pending_reminders() -> list[dict[str, Any]]:
    with connect() as connection:
        rows = connection.execute(
            "SELECT id, message, due_at FROM reminders WHERE status = 'pending' ORDER BY due_at"
        ).fetchall()
    return [dict(row) for row in rows]


def due_reminders(now: datetime) -> list[dict[str, Any]]:
    stamp = now.isoformat(timespec="seconds")
    with connect() as connection:
        rows = connection.execute(
            "SELECT id, message, due_at FROM reminders WHERE status = 'pending' AND due_at <= ? ORDER BY due_at",
            (stamp,),
        ).fetchall()
    return [dict(row) for row in rows]


def mark_sent(reminder_id: str) -> None:
    with connect() as connection:
        connection.execute(
            "UPDATE reminders SET status = 'sent', sent_at = ? WHERE id = ? AND status = 'pending'",
            (_now().isoformat(timespec="seconds"), reminder_id),
        )


def cancel_reminder(reminder_id: str) -> bool:
    with connect() as connection:
        cursor = connection.execute(
            "UPDATE reminders SET status = 'cancelled' WHERE id = ? AND status = 'pending'",
            (reminder_id,),
        )
        return cursor.rowcount == 1


def add_note(note_id: str, text: str, due_on: Optional[str] = None) -> None:
    with connect() as connection:
        connection.execute(
            "INSERT INTO notes (id, text, created_at, status, due_on) VALUES (?, ?, ?, 'open', ?)",
            (note_id, text, _now().isoformat(timespec="seconds"), due_on),
        )


def open_notes() -> list[dict[str, Any]]:
    with connect() as connection:
        rows = _open_rows(connection)
    return [dict(row) for row in rows]


def notes_to_chase(today) -> list[dict[str, Any]]:
    stamp = today.isoformat()
    with connect() as connection:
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
    with connect() as connection:
        connection.execute(
            "UPDATE notes SET last_chased_on = ? WHERE id = ? AND status = 'open'",
            (today.isoformat(), note_id),
        )


def _open_rows(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    return connection.execute(
        """
        SELECT id, text, created_at, due_on FROM notes
        WHERE status = 'open'
        ORDER BY CASE WHEN due_on IS NULL THEN 1 ELSE 0 END, due_on, created_at
        """
    ).fetchall()


def _match_open(rows: list[sqlite3.Row], named: str) -> sqlite3.Row:
    """Id, exact text, a 1-based index in the open list, then a unique text part."""
    by_id = [row for row in rows if row["id"] == named]
    if by_id:
        return by_id[0]
    folded = named.casefold()
    exact = [row for row in rows if str(row["text"]).casefold() == folded]
    if exact:
        return exact[0]
    if named.isdigit():
        index = int(named)
        if 1 <= index <= len(rows):
            return rows[index - 1]
        raise NoMatch(f"Nothing matches {named}.")
    return _one_match(rows, named, lambda row: str(row["text"]))


def finish_note(named: str) -> dict[str, Any]:
    """Close the open Note with this id, list number, or matching text. Raises NoMatch."""
    with connect() as connection:
        note = _match_open(_open_rows(connection), named)
        connection.execute(
            "UPDATE notes SET status = 'done', done_at = ? WHERE id = ?",
            (_now().isoformat(timespec="seconds"), note["id"]),
        )
    return dict(note)


def postpone_note(named: str, due_on: str) -> dict[str, Any]:
    """Keep the Note open and move its due day. Raises NoMatch."""
    with connect() as connection:
        note = _match_open(_open_rows(connection), named)
        connection.execute(
            "UPDATE notes SET due_on = ? WHERE id = ? AND status = 'open'",
            (due_on, note["id"]),
        )
    found = dict(note)
    found["due_on"] = due_on
    return found


def list_themes() -> list[str]:
    with connect() as connection:
        rows = connection.execute("SELECT name FROM themes ORDER BY created_at").fetchall()
    return [str(row["name"]) for row in rows]


def add_theme(name: str) -> bool:
    """False when the Theme is already followed, ignoring case. Raises ThemeLimitReached past MAX_THEMES."""
    folded = name.casefold()
    with connect() as connection:
        existing = [str(row["name"]) for row in connection.execute("SELECT name FROM themes")]
        if any(theme.casefold() == folded for theme in existing):
            return False
        if len(existing) >= MAX_THEMES:
            raise ThemeLimitReached(f"The user already follows {MAX_THEMES} themes. Remove one first.")
        connection.execute(
            "INSERT INTO themes (name, created_at) VALUES (?, ?)",
            (name, _now().isoformat(timespec="seconds")),
        )
    return True


def remove_theme(named: str) -> str:
    """Stop following the Theme that matches; returns its full name. Raises NoMatch."""
    with connect() as connection:
        rows = connection.execute("SELECT name FROM themes").fetchall()
        theme = str(_one_match(rows, named, lambda row: str(row["name"]))["name"])
        connection.execute("DELETE FROM themes WHERE name = ?", (theme,))
    return theme


def seen_job_keys() -> tuple[set[str], set[str]]:
    """Adzuna ids (or posting URLs used as ids) and posting URLs already sent in a Job digest."""
    with connect() as connection:
        rows = connection.execute("SELECT id, url FROM seen_jobs").fetchall()
    ids = {str(row["id"]) for row in rows if row["id"]}
    urls = {str(row["url"]) for row in rows if row["url"]}
    return ids, urls


def remember_seen_jobs(jobs: list[tuple[str, str]], sent_at: Optional[datetime] = None) -> None:
    """Record listings that a Job digest posted to Slack. Duplicate ids are ignored."""
    stamp = (sent_at or _now()).isoformat(timespec="seconds")
    rows = [(job_id, url, stamp) for job_id, url in jobs if job_id]
    if not rows:
        return
    with connect() as connection:
        connection.executemany(
            "INSERT OR IGNORE INTO seen_jobs (id, url, sent_at) VALUES (?, ?, ?)",
            rows,
        )


def sent_job_digest_texts() -> list[str]:
    """Bodies of Job digests that already went to Slack. Used to seed seen jobs after upgrade."""
    with connect() as connection:
        rows = connection.execute(
            "SELECT text FROM deliveries WHERE key LIKE 'jobs:%' AND status = 'sent' AND text IS NOT NULL"
        ).fetchall()
    return [str(row["text"]) for row in rows]


def get_setting(key: str) -> Optional[str]:
    with connect() as connection:
        row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return None if row is None else str(row["value"])


def set_setting(key: str, value: str) -> None:
    with connect() as connection:
        connection.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
