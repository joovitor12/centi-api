import pytest

import app.llm
import tools.memory


class FakeModel:
    max_tokens = None

    def __init__(self, setting):
        self.setting = setting
        self.prompts = []

    def response(self, messages):
        self.prompts.append(messages[0].content)
        return type("Reply", (), {"content": "  done  "})()


def test_complete_uses_the_agent_model_setting_unchanged(monkeypatch):
    models = []

    def get_model(setting):
        models.append(FakeModel(setting))
        return models[-1]

    monkeypatch.setattr(app.llm, "get_model", get_model)
    monkeypatch.setenv("CENTI_MODEL", "anthropic:claude-sonnet-5")

    assert app.llm.complete("hi", max_tokens=42) == "done"
    assert models[0].setting == "anthropic:claude-sonnet-5"
    assert models[0].max_tokens == 42
    assert models[0].prompts == ["hi"]


class FakeMem0Client:
    def __init__(self):
        self.queries = []

    def search(self, query, filters, top_k, threshold):
        self.queries.append((query, filters))
        return {"results": [{"memory": "Ana  prefers short decks"}, {"memory": "Ana  prefers short decks"}, {"text": "Meets on Fridays"}]}


@pytest.fixture
def memory(monkeypatch):
    built = []

    class FakeTool:
        user_id = "centi"

        def __init__(self, **kwargs):
            built.append(self)
            self.client = FakeMem0Client()

    monkeypatch.setattr(tools.memory, "_tool", None)
    monkeypatch.setattr(tools.memory, "CentiMem0Tools", FakeTool)
    monkeypatch.setenv("MEM0_API_KEY", "test")
    return built


def test_agent_and_meeting_prep_share_one_memory_client(memory):
    agent_tool = tools.memory.build_memory()
    facts = tools.memory.search_facts("Design review Ana")

    assert facts == ["Ana prefers short decks", "Meets on Fridays"]
    assert len(memory) == 1
    assert agent_tool.client.queries == [("Design review Ana", {"user_id": "centi"})]


def test_default_runtime_is_cloud_openrouter(monkeypatch):
    monkeypatch.delenv("CENTI_RUNTIME", raising=False)
    monkeypatch.delenv("CENTI_MODEL", raising=False)

    assert app.llm.runtime() == "cloud"
    assert app.llm.model_setting() == "openrouter:gpt-5.5"
    assert app.llm.agent_model() == "openrouter:gpt-5.5"


def test_cloud_memory_still_uses_openrouter(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "cloud-key")
    config = tools.memory.local_mem0_config(tmp_path)

    assert config["llm"]["provider"] == "openai"
    assert config["llm"]["config"]["model"] == "openai/gpt-4.1-mini"
    assert config["embedder"]["config"]["model"] == "openai/text-embedding-3-small"
    assert config["embedder"]["config"]["openai_base_url"] == app.llm.OPENROUTER_BASE_URL
    assert config["embedder"]["config"]["api_key"] == "cloud-key"
    assert "embedding_model_dims" not in config["vector_store"]["config"]


def test_local_runtime_uses_ollama_without_openrouter_key(tmp_path, monkeypatch):
    monkeypatch.setenv("CENTI_RUNTIME", "local")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("CENTI_MODEL", raising=False)
    monkeypatch.setenv("CENTI_OLLAMA_HOST", "http://ollama.internal:11434/")

    assert app.llm.model_setting() == "ollama:qwen3.8:27b"
    model = app.llm.build_model()
    assert model.id == "qwen3.8:27b"
    assert model.host == "http://ollama.internal:11434"
    assert model.api_key is None

    config = tools.memory.local_mem0_config(tmp_path)
    assert config["llm"]["provider"] == "ollama"
    assert config["llm"]["config"]["model"] == "qwen3.8:27b"
    assert config["llm"]["config"]["ollama_base_url"] == "http://ollama.internal:11434"
    assert config["embedder"]["provider"] == "ollama"
    assert config["embedder"]["config"]["model"] == "nomic-embed-text"
    assert config["embedder"]["config"]["embedding_dims"] == 768
    assert config["vector_store"]["config"]["embedding_model_dims"] == 768
    packed = str(config)
    assert "openrouter" not in packed.lower()
    assert "OPENROUTER" not in packed


def test_local_memory_ignores_openrouter_api_key(tmp_path, monkeypatch):
    monkeypatch.setenv("CENTI_RUNTIME", "local")
    monkeypatch.setenv("OPENROUTER_API_KEY", "must-not-be-used")
    config = tools.memory.local_mem0_config(tmp_path)

    assert config["llm"]["provider"] == "ollama"
    assert config["embedder"]["provider"] == "ollama"
    assert "must-not-be-used" not in str(config)
    assert "openai_base_url" not in config["embedder"]["config"]


def test_local_complete_does_not_need_openrouter(monkeypatch):
    models = []

    class LocalModel:
        max_tokens = None
        id = "qwen3.8:27b"

        def response(self, messages):
            return type("Reply", (), {"content": " local "})()

    monkeypatch.setenv("CENTI_RUNTIME", "local")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(app.llm, "build_model", lambda: models.append(LocalModel()) or models[-1])

    assert app.llm.complete("hi") == "local"
    assert models[0].max_tokens == 700


def test_unknown_runtime_is_rejected(monkeypatch):
    monkeypatch.setenv("CENTI_RUNTIME", "hybrid")
    with pytest.raises(ValueError, match="cloud or local"):
        app.llm.runtime()
