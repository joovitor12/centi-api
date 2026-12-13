"""Post top-level Slack DMs in the conversation instead of under the message."""

import contextlib
from typing import Any, Dict

from agno.os.interfaces.slack import context as slack_context
from agno.os.interfaces.slack import executor as slack_executor
from agno.os.interfaces.slack import helpers as slack_helpers
from agno.run.authorization import authorization_scope

from app.tracing import chat_turn

_original_extract = slack_helpers.extract_event_context


def _top_level_dm(event: Dict[str, Any]) -> bool:
    if event.get("channel_type") != "im":
        return False
    thread_ts = event.get("thread_ts")
    return not thread_ts or thread_ts == event.get("ts")


def extract_event_context(event: Dict[str, Any]) -> Dict[str, Any]:
    raw = _original_extract(event)
    # A DM that is not already inside a thread has no thread to answer in.
    if _top_level_dm(event):
        raw["thread_id"] = None
    return raw


async def run_event(event_context: Any, client: Any, ctx: Any) -> None:
    parked = False
    try:
        if event_context.stopped or await slack_executor._already_handled(ctx, event_context.run_id):
            return
        scope = (
            authorization_scope(lambda: event_context.authority)
            if event_context.authority is not None
            else contextlib.nullcontext()
        )
        with scope, chat_turn():
            # Slack only streams a top-level message in channels that are one session.
            # A normal DM returns invalid_thread_ts, so that reply is a channel post.
            stream = (
                ctx.streaming
                and event_context.thread_ts is not None
                and (event_context.event.get("user") or event_context.event.get("channel_type") == "im")
            )
            if stream:
                parked = await slack_executor._run_streaming(event_context, client, ctx)
            else:
                parked = await slack_executor._run_non_streaming(event_context, client, ctx)
    finally:
        if not parked:
            ctx.runs.unregister(event_context.run_id)


def apply_dm_chat_replies() -> None:
    slack_helpers.extract_event_context = extract_event_context
    slack_context.extract_event_context = extract_event_context
    slack_executor.run_event = run_event
