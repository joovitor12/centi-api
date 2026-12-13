"""Langfuse tracing. Agent runs, model calls and tool calls come from the OpenInference agno instrumentation;
the Nudges Centi writes with a model add their own named observations. Off unless the Langfuse keys are set."""

import re
from contextlib import contextmanager
from os import getenv
from typing import Any, Iterator, Optional

from agno.utils.log import log_info

_SECRETS = re.compile(
    r"xox[abeoprs]-[A-Za-z0-9-]+"
    r"|sk-(?:or-|lf-|proj-)?[A-Za-z0-9_-]{16,}"
    r"|ya29\.[A-Za-z0-9._-]+"
    r"|1//[A-Za-z0-9_-]{20,}"
)
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")

_enabled = False


def tracing_enabled() -> bool:
    return _enabled


def mask_text(value: str) -> str:
    """Tokens never leave the process; email addresses are reduced to their domain."""
    value = _SECRETS.sub("[SECRET]", value)
    return _EMAIL.sub(lambda match: "[email]@" + match.group(0).split("@", 1)[1], value)


def _mask_otel_spans(*, params: Any) -> Optional[Any]:
    from langfuse.types import MaskOtelSpansResult, OtelSpanPatch

    patches = {}
    for identifier, span in params.spans.items():
        replacements = {}
        for key, value in (span.attributes or {}).items():
            if isinstance(value, str):
                masked = mask_text(value)
                if masked != value:
                    replacements[key] = masked
        if replacements:
            patches[identifier] = OtelSpanPatch(set_attributes=replacements)
    return MaskOtelSpansResult(span_patches=patches)


def setup_tracing(**client_options: Any) -> bool:
    """Start sending traces to Langfuse. Call after the environment is loaded and before the agent runs."""
    global _enabled
    if _enabled:
        return True
    if not (getenv("LANGFUSE_PUBLIC_KEY") and getenv("LANGFUSE_SECRET_KEY")):
        return False

    import os

    from langfuse import Langfuse
    from openinference.instrumentation.agno import AgnoInstrumentor

    # OpenInference writes one attribute per message and per tool schema. Past OpenTelemetry's default of 128,
    # each new attribute evicts the oldest, which are the model input and the user's messages.
    os.environ.setdefault("OTEL_SPAN_ATTRIBUTE_COUNT_LIMIT", "4096")

    environment = getenv("LANGFUSE_TRACING_ENVIRONMENT") or ("production" if getenv("RENDER") else "development")
    Langfuse(
        environment=environment,
        release=getenv("RENDER_GIT_COMMIT") or None,
        mask_otel_spans=_mask_otel_spans,
        **client_options,
    )
    AgnoInstrumentor().instrument()
    _enabled = True
    log_info(f"Langfuse tracing on ({environment})")
    return True


class _Quiet:
    def update(self, **_: Any) -> None:
        pass


@contextmanager
def observation(
    name: str,
    *,
    as_type: str = "span",
    input: Any = None,
    metadata: Optional[dict[str, Any]] = None,
    tags: Optional[list[str]] = None,
) -> Iterator[Any]:
    """A named step in the current trace, or a new trace when none is active. Does nothing while tracing is off.
    Names are verb-first and stable: dashboards and evaluators select observations by name."""
    if not _enabled:
        yield _Quiet()
        return
    from langfuse import get_client, propagate_attributes

    with get_client().start_as_current_observation(name=name, as_type=as_type, input=input, metadata=metadata) as current:
        if tags:
            with propagate_attributes(tags=tags):
                yield current
        else:
            yield current


@contextmanager
def chat_turn() -> Iterator[None]:
    """Names the trace of one Slack message the agent answers; the agent run under it carries session and user."""
    if not _enabled:
        yield
        return
    from langfuse import propagate_attributes

    with propagate_attributes(trace_name="reply-to-slack-message", tags=["chat"]):
        yield


def flush_tracing() -> None:
    if _enabled:
        from langfuse import get_client

        get_client().flush()
