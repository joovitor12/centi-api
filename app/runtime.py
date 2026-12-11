"""Place hosted state on the persistent disk before the agent opens its files."""

from os import getenv
from pathlib import Path


def prepare_runtime() -> None:
    root = getenv("CENTI_DATA_DIR", "").strip()
    if not root:
        return
    google = Path(root) / "google"
    google.mkdir(parents=True, exist_ok=True)
    _write_once("GOOGLE_CREDENTIALS_JSON", google / "credentials.json")
    _write_once("GOOGLE_TOKEN_JSON", google / "token.json")
    _write_once("GMAIL_TOKEN_JSON", google / "gmail_token.json")


def _write_once(env_name: str, path: Path) -> None:
    if path.is_file():
        return
    value = getenv(env_name, "").strip()
    if value:
        path.write_text(value, encoding="utf-8")
