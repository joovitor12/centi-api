from os import getenv
from pathlib import Path

from agno.db.sqlite import SqliteDb

ROOT = Path(__file__).resolve().parents[1]


def data_dir() -> Path:
    configured = getenv("CENTI_DATA_DIR", "").strip()
    path = Path(configured) if configured else ROOT / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_db() -> SqliteDb:
    return SqliteDb(db_file=str(data_dir() / "centi.db"))
