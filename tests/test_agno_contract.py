"""Centi patches and subclasses a few private parts of agno. An agno upgrade that moves them should fail here,
not in production when someone writes in Slack."""

import inspect

import pytest
from agno.os.interfaces.slack import context as slack_context
from agno.os.interfaces.slack import executor as slack_executor
from agno.os.interfaces.slack import helpers as slack_helpers

import app.slack_replies as slack_replies


def parameters(function) -> list[str]:
    return list(inspect.signature(function).parameters)


@pytest.fixture
def patched(monkeypatch):
    for module, name in (
        (slack_helpers, "extract_event_context"),
        (slack_context, "extract_event_context"),
        (slack_executor, "run_event"),
        (slack_executor, "_reply"),
    ):
        monkeypatch.setattr(module, name, getattr(module, name))
    slack_replies.apply_dm_chat_replies()


def test_the_slack_functions_centi_replaces_keep_their_shape():
    assert parameters(slack_executor.run_event) == parameters(slack_replies.run_event)
    assert parameters(slack_executor._reply) == parameters(slack_replies.reply)
    assert parameters(slack_helpers.extract_event_context) == parameters(slack_replies.extract_event_context)
    assert parameters(slack_context.extract_event_context) == parameters(slack_replies.extract_event_context)


def test_the_slack_functions_centi_calls_still_exist():
    for name in ("_already_handled", "_run_streaming", "_run_non_streaming"):
        assert inspect.iscoroutinefunction(getattr(slack_executor, name)), name
    assert parameters(slack_executor._run_streaming)[:3] == ["event_context", "client", "ctx"]
    assert parameters(slack_executor._run_non_streaming)[:3] == ["event_context", "client", "ctx"]


def test_replies_look_up_reply_by_module_name_so_the_patch_reaches_them():
    source = inspect.getsource(slack_executor._post_response)
    assert "await _reply(" in source


def test_applying_the_patches_replaces_agnos_functions(patched):
    assert slack_executor.run_event is slack_replies.run_event
    assert slack_executor._reply is slack_replies.reply
    assert slack_helpers.extract_event_context is slack_replies.extract_event_context
    assert slack_context.extract_event_context is slack_replies.extract_event_context


def test_the_agno_tool_internals_centi_builds_on_still_exist():
    from agno.tools.google.calendar import GoogleCalendarTools
    from agno.tools.mem0 import Mem0Tools

    assert "run_context" in parameters(Mem0Tools._get_user_id)
    assert isinstance(inspect.getattr_static(GoogleCalendarTools, "service"), property)
    assert "calendar_id" in parameters(GoogleCalendarTools.__init__)
