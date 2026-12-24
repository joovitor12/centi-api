from os import getenv
from typing import Union

from agno.models.base import Model
from agno.models.message import Message
from agno.models.utils import get_model

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
CLOUD_MODEL = "openrouter:gpt-5.5"
LOCAL_MODEL = "qwen3.8:27b"
DEFAULT_OLLAMA_HOST = "http://localhost:11434"
RUNTIME_CLOUD = "cloud"
RUNTIME_LOCAL = "local"


def runtime() -> str:
    """cloud keeps today's OpenRouter setup. local talks to Ollama on this machine."""
    value = (getenv("CENTI_RUNTIME") or RUNTIME_CLOUD).strip().lower() or RUNTIME_CLOUD
    if value not in {RUNTIME_CLOUD, RUNTIME_LOCAL}:
        raise ValueError("CENTI_RUNTIME must be cloud or local.")
    return value


def is_local() -> bool:
    return runtime() == RUNTIME_LOCAL


def ollama_host() -> str:
    """Ollama base URL without a trailing slash. CENTI_OLLAMA_HOST wins over OLLAMA_HOST."""
    host = (getenv("CENTI_OLLAMA_HOST") or getenv("OLLAMA_HOST") or DEFAULT_OLLAMA_HOST).strip()
    return host.rstrip("/") or DEFAULT_OLLAMA_HOST


def local_chat_model() -> str:
    """Ollama model tag for the agent, one-off completions, and local Mem0 fact extraction."""
    configured = (getenv("CENTI_MODEL") or "").strip()
    if not configured or configured == CLOUD_MODEL:
        return LOCAL_MODEL
    if configured.startswith("ollama:"):
        model_id = configured.split(":", 1)[1].strip()
        return model_id or LOCAL_MODEL
    provider, separator, _rest = configured.partition(":")
    if separator and provider.lower() in {"openrouter", "openai", "openai-chat", "anthropic", "google"}:
        raise ValueError(
            f"CENTI_RUNTIME=local cannot use CENTI_MODEL={configured}. "
            f"Unset CENTI_MODEL or set an Ollama tag such as {LOCAL_MODEL}."
        )
    return configured


def model_setting() -> str:
    """The model Centi talks with, as provider:model. The agent and every one-off completion use it."""
    if is_local():
        return f"ollama:{local_chat_model()}"
    return getenv("CENTI_MODEL", CLOUD_MODEL)


def build_model() -> Model:
    """Cloud uses Agno's provider:model string. Local builds Ollama with the configured host."""
    if is_local():
        from agno.models.ollama import Ollama

        # api_key=None keeps a leftover OLLAMA_API_KEY from sending local calls to Ollama Cloud.
        return Ollama(id=local_chat_model(), host=ollama_host(), api_key=None)
    return get_model(model_setting())


def complete(prompt: str, max_tokens: int = 700) -> str:
    model = build_model()
    model.max_tokens = max_tokens
    response = model.response(messages=[Message(role="user", content=prompt)])
    return (response.content or "").strip()


def agent_model() -> Union[Model, str]:
    """What the Agno agent should be given: a provider string in cloud mode, an Ollama model locally."""
    if is_local():
        return build_model()
    return model_setting()
