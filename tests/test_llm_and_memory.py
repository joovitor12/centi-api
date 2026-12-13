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
