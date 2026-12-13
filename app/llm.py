from os import getenv

from agno.models.message import Message
from agno.models.utils import get_model

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


def model_setting() -> str:
    """The model Centi talks with, as provider:model. The agent and every one-off completion use it."""
    return getenv("CENTI_MODEL", "openrouter:gpt-5.5")


def complete(prompt: str, max_tokens: int = 700) -> str:
    model = get_model(model_setting())
    model.max_tokens = max_tokens
    response = model.response(messages=[Message(role="user", content=prompt)])
    return (response.content or "").strip()
