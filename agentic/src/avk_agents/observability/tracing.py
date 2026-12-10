"""Opt-in OpenTelemetry tracing with redaction before export (plan §§12 and 15 R9)."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence

from opentelemetry.context import Context
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan, Span, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.sdk.util.instrumentation import InstrumentationScope
from opentelemetry.trace import Link, SpanContext, Status, TraceState
from opentelemetry.util.types import Attributes, AttributeValue

from avk_agents.governance.redaction import REDACTED, denied_field, scrub_text

from ._otlp import OTLPHTTPExporter

_SERVICE = "avk-agents"
_DROP_ATTRIBUTES = frozenset(
    {
        "process.command_line",
        "process.command_args",
        "process.executable.path",
        "process.owner",
        "exception.stacktrace",
        "url.full",
        "url.query",
        "http.url",
        "http.target",
        "db.statement",
        "db.query.text",
        "gen_ai.input.messages",
        "gen_ai.output.messages",
        "gen_ai.prompt",
        "gen_ai.completion",
        "llm.prompts",
        "llm.completions",
        "enduser.id",
        "user.id",
        "session.id",
    }
)
_PAYLOAD_PREFIXES = ("input.", "output.", "request.body", "response.body", "gen_ai.content.")


def _value(value: AttributeValue) -> AttributeValue:
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, bytes):
        return REDACTED
    if isinstance(value, Mapping):
        return _attributes(value)
    if isinstance(value, Sequence):
        return tuple(_value(entry) for entry in value)
    return value


def _attributes(attrs: Attributes) -> dict[str, AttributeValue]:
    return {
        scrub_text(key): _value(value)
        for key, value in (attrs or {}).items()
        if not denied_field(key)
        and key.lower() not in _DROP_ATTRIBUTES
        and not key.lower().startswith(_PAYLOAD_PREFIXES)
        and key.lower() not in {"input", "output"}
    }


def _context(context: SpanContext) -> SpanContext:
    # Vendor trace-state values are outside our control. Preserve trace and parent identity.
    return SpanContext(
        context.trace_id, context.span_id, context.is_remote, context.trace_flags, TraceState()
    )


def _redacted_span(span: ReadableSpan) -> ReadableSpan:
    scope = span.instrumentation_scope
    context = span.get_span_context()
    resource = _attributes(span.resource.attributes)
    if span.resource.attributes.get("service.name") == _SERVICE:
        resource["service.name"] = _SERVICE
    return ReadableSpan(
        name=scrub_text(span.name),
        context=_context(context) if context else None,
        parent=_context(span.parent) if span.parent else None,
        resource=Resource(resource),
        attributes=_attributes(span.attributes),
        events=tuple(
            Event(scrub_text(event.name), _attributes(event.attributes), event.timestamp)
            for event in span.events
        ),
        links=tuple(
            Link(_context(link.context), _attributes(link.attributes)) for link in span.links
        ),
        kind=span.kind,
        status=Status(
            span.status.status_code,
            scrub_text(span.status.description) if span.status.description else None,
        ),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=InstrumentationScope(
            scrub_text(scope.name),
            scrub_text(scope.version) if scope.version else None,
            attributes=_attributes(scope.attributes),
        )
        if scope
        else None,
    )


class RedactingSpanProcessor(SpanProcessor):
    """Forward only a scrubbed span to the exporting processor (plan §15 R9)."""

    def __init__(self, downstream: SpanProcessor) -> None:
        self._downstream = downstream

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        # Export processors need only completed spans. Never forward the mutable original.
        return None

    def on_end(self, span: ReadableSpan) -> None:
        self._downstream.on_end(_redacted_span(span))

    def shutdown(self) -> None:
        self._downstream.shutdown()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return self._downstream.force_flush(timeout_millis)


def configure_tracing(
    *,
    environ: Mapping[str, str] | None = None,
    exporter: SpanExporter | None = None,
) -> TracerProvider | None:
    """Return a provider for service wiring, without changing the application's global provider."""
    env = os.environ if environ is None else environ
    mode = env.get("AVK_AGENTS_TRACING", "").strip().lower()
    if mode not in {"console", "otlp"}:
        return None
    processor: SpanProcessor
    if mode == "console":
        processor = SimpleSpanProcessor(exporter or ConsoleSpanExporter())
    else:
        processor = BatchSpanProcessor(exporter or OTLPHTTPExporter(env))
    provider = TracerProvider(resource=Resource({"service.name": _SERVICE}))
    provider.add_span_processor(RedactingSpanProcessor(processor))
    return provider
