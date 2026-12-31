from datetime import datetime

import pytest

from app.clock import ZONE
from app.delivery import Message


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CENTI_DATA_DIR", str(tmp_path))
    for name in (
        "CENTI_BRIEFING_AT",
        "CENTI_DIGEST_AT",
        "CENTI_EVENING_AT",
        "CENTI_RUNTIME",
        "CENTI_MODEL",
        "CENTI_OLLAMA_HOST",
        "CENTI_EMBED_MODEL",
        "CENTI_EMBED_DIMS",
        "MEM0_MODEL",
        "OLLAMA_HOST",
        "OLLAMA_API_KEY",
        "RENDER",
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "ADZUNA_APP_ID",
        "ADZUNA_APP_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


class RecordingSender:
    def __init__(self) -> None:
        self.sent: list[Message] = []
        self.failures = 0

    def send(self, message: Message) -> None:
        if self.failures:
            self.failures -= 1
            raise RuntimeError("Slack is down")
        self.sent.append(message)

    @property
    def texts(self) -> list[str]:
        return [message.text for message in self.sent]


@pytest.fixture
def sender() -> RecordingSender:
    return RecordingSender()


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=ZONE)
