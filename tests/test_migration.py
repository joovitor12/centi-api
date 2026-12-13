import sqlite3

from app.delivery import delivered
from db.nudges import get_setting, list_themes


def test_old_sent_records_move_into_the_delivery_log(data_dir):
    legacy = sqlite3.connect(data_dir / "nudges.db")
    legacy.executescript(
        """
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE meeting_preps (event_key TEXT PRIMARY KEY, sent_at TEXT NOT NULL);
        INSERT INTO settings VALUES ('last_briefing_on', '2026-12-12'), ('digest_retry_after', 'x');
        INSERT INTO meeting_preps VALUES ('evt|2026-12-12T10:00:00-03:00', '2026-12-12T09:45:00-03:00');
        """
    )
    legacy.commit()
    legacy.close()

    assert delivered("briefing:2026-12-12")
    assert delivered("prep:evt|2026-12-12T10:00:00-03:00")
    assert get_setting("last_briefing_on") is None
    assert get_setting("digest_retry_after") is None


def test_interests_become_themes_and_todays_digest_counts_as_sent(data_dir):
    legacy = sqlite3.connect(data_dir / "nudges.db")
    legacy.executescript(
        """
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE interests (topic TEXT PRIMARY KEY, created_at TEXT NOT NULL);
        INSERT INTO interests VALUES ('Artificial Intelligence', '2026-12-01T10:00:00-03:00');
        INSERT INTO settings VALUES ('last_digest_on', '2026-12-12');
        """
    )
    legacy.commit()
    legacy.close()

    assert list_themes() == ["Artificial Intelligence"]
    assert delivered("inbox:2026-12-12")
    assert delivered("newsletter:2026-12-12:artificial intelligence")
