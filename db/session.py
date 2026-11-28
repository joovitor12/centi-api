from pathlib import Path

from agno.db.sqlite import SqliteDb

ROOT = Path(__file__).resolve().parents[1]


def data_dir() -> Path:
    path = ROOT / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_db() -> SqliteDb:
    return SqliteDb(db_file=str(data_dir() / "centi.db"))
