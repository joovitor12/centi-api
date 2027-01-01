import json

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import app.newsletter
import app.tracing
from app.tracing import mask_text, setup_tracing
from tests.conftest import at


def _offline(*args, **kwargs):
    raise TimeoutError("offline")


def test_masking_hides_tokens_and_email_names():
    text = "token xoxb-123-456-abcDEF key sk-or-v1-abcdefghijklmnopqrstuv from ana.silva@example.com"

    assert mask_text(text) == "token [SECRET] key [SECRET] from [email]@example.com"


def test_tracing_stays_off_without_keys(monkeypatch):
    monkeypatch.setattr(app.tracing, "_enabled", False)

    assert setup_tracing() is False
    with app.tracing.observation("anything") as step:
        step.update(output="ignored")


@pytest.fixture(scope="module")
def exporter():
    import os

    os.environ["LANGFUSE_PUBLIC_KEY"] = "pk-lf-test"
    os.environ["LANGFUSE_SECRET_KEY"] = "sk-lf-test"
    spans = InMemorySpanExporter()
    try:
        setup_tracing(span_exporter=spans, base_url="http://localhost:9", flush_at=1)
    finally:
        del os.environ["LANGFUSE_PUBLIC_KEY"], os.environ["LANGFUSE_SECRET_KEY"]
    return spans


def test_a_long_conversation_keeps_its_input(exporter):
    from opentelemetry import trace

    exporter.clear()
    tracer = trace.get_tracer("openinference.instrumentation.agno")
    attributes = {"input.value": '{"messages": [{"role": "user", "content": "summarize my inbox"}]}'}
    attributes.update({f"llm.input_messages.{index}.message.content": "earlier turn" for index in range(300)})
    with tracer.start_as_current_span("OpenRouter.ainvoke", attributes=attributes):
        pass
    app.tracing.flush_tracing()

    span = next(span for span in exporter.get_finished_spans() if span.name == "OpenRouter.ainvoke")
    assert "summarize my inbox" in span.attributes["input.value"]
    assert span.dropped_attributes == 0


def test_a_newsletter_is_one_named_trace_with_masked_data(exporter, monkeypatch):
    items = [{"title": "Labs ship models", "source": "Example", "link": "https://example.com/a?mail=ana@example.com"}]
    monkeypatch.setattr(app.newsletter, "headlines", lambda theme, limit: items)
    monkeypatch.setattr(app.newsletter, "urlopen", _offline)

    monkeypatch.setattr(
        app.newsletter,
        "complete",
        lambda prompt, max_tokens: json.dumps({"overview": "Models shipped.", "summaries": ["Labs shipped models."]}),
    )
    exporter.clear()

    app.newsletter.compose_newsletter("Artificial intelligence", at(12, 8).date())
    app.tracing.flush_tracing()

    spans = {span.name: span for span in exporter.get_finished_spans()}
    root, headlines_step, articles_step = spans["write-newsletter"], spans["fetch-headlines"], spans["fetch-articles"]
    assert headlines_step.parent.span_id == root.context.span_id
    assert articles_step.parent.span_id == root.context.span_id
    assert root.parent is None
    assert root.attributes["langfuse.observation.type"] == "chain"
    assert headlines_step.attributes["langfuse.observation.type"] == "retriever"
    assert articles_step.attributes["langfuse.observation.type"] == "retriever"
    assert "Models shipped." in root.attributes["langfuse.observation.output"]
    assert root.attributes["langfuse.environment"] == "development"
    assert "nudge" in root.attributes["langfuse.trace.tags"]
    assert "ana@example.com" not in headlines_step.attributes["langfuse.observation.output"]
