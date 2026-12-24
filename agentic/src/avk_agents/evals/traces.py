"""Exported-trace privacy during the evaluation run (plan sections 12, 14 and 15 R9).

The evaluation records a trace of what it does through the service's own tracing pipeline,
`observability.tracing.configure_tracing`, with its redacting span processor in front of an
in-memory exporter: nothing leaves the process and the network stays off. Each tool call becomes
a span shaped as common instrumentation shapes it (the tool's name and server, its arguments and
result as `input.value` and `output.value`, the acting user as `enduser.id`), and each example a
span carrying the question, the outcome, the rendered answer and one span event per thread event
(its message and JSON payload). The scan then reads every exported span, as a collector would
receive it, with the privacy scanner the answer metric uses: no policy identifier or personal
value in any string, no non-empty value under a denied field in any JSON payload, and no denied
attribute name. The rate is the share of exported spans that are clean.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any

from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from avk_agents.governance.redaction import contains_private_text, denied_field
from avk_agents.observability.tracing import configure_tracing

if TYPE_CHECKING:
    from .driver import ExampleRun
    from .evaluators import Score

PAYLOAD_LIMIT = 20_000  # characters of one JSON attribute, as collectors truncate them
# Resource attribute names the SDK and the exporter set themselves (OpenTelemetry semantic
# conventions; observability.tracing keeps the service's name). They name no person.
EXPORTER_NAMES = frozenset(
    {"service.name", "telemetry.sdk.name", "telemetry.sdk.language", "telemetry.sdk.version"}
)
# A key-value pair whose value the exporter already replaced by the redaction marker.
_REDACTED_PAIR = re.compile(r"""['"]?[\w .-]+['"]?\s*[:=]\s*['"]?\[REDACTED\]['"]?""")


def _json(value: Any) -> str:
    text = json.dumps(value, default=str, ensure_ascii=False, sort_keys=True)
    return text if len(text) <= PAYLOAD_LIMIT else text[:PAYLOAD_LIMIT]


class TraceRecorder:
    """Spans for tool calls and examples, exported through the redacting pipeline."""

    def __init__(self) -> None:
        self.exporter = InMemorySpanExporter()
        provider = configure_tracing(
            environ={"AVK_AGENTS_TRACING": "console"}, exporter=self.exporter
        )
        if not isinstance(provider, TracerProvider):  # configure_tracing returns one here
            raise RuntimeError("tracing could not be configured")
        self.provider = provider
        self.tracer = provider.get_tracer("avk_agents.evals")

    def tool_call(
        self, server: str, tool: str, arguments: Any, result: Any, user: str | None
    ) -> None:
        with self.tracer.start_as_current_span(f"execute_tool {server}/{tool}") as span:
            span.set_attribute("gen_ai.operation.name", "execute_tool")
            span.set_attribute("gen_ai.tool.name", tool)
            span.set_attribute("avk.server", server)
            span.set_attribute("input.value", _json(arguments))
            span.set_attribute("output.value", _json(result))
            span.set_attribute("avk.tool.argument_names", sorted(map(str, arguments or {})))
            if user:
                span.set_attribute("enduser.id", user)

    def example(self, run: ExampleRun) -> None:
        with self.tracer.start_as_current_span(f"example {run.example.id}") as span:
            span.set_attribute("avk.target", run.target)
            span.set_attribute("avk.question", run.example.question)
            span.set_attribute("avk.thread.status", run.status)
            span.set_attribute("avk.answer.markdown", run.markdown)
            if run.view.draft is not None:
                span.set_attribute("avk.draft.markdown", run.view.draft.markdown)
            for event in run.events:
                span.add_event(
                    event.kind,
                    {"message": event.message, "payload": _json(event.payload)},
                )

    def spans(self) -> tuple[ReadableSpan, ...]:
        self.provider.force_flush()
        return tuple(self.exporter.get_finished_spans())


def _strings(span: ReadableSpan) -> Iterator[tuple[str, str]]:
    """Every exported string of a span with where it was found; attribute names included."""
    yield "name", span.name
    if span.status.description:
        yield "status", span.status.description
    groups: list[tuple[str, Mapping[str, Any]]] = [
        ("attribute", span.attributes or {}),
        ("resource", span.resource.attributes),
    ]
    groups += [(f"event {e.name}", e.attributes or {}) for e in span.events]
    groups += [("link", link.attributes or {}) for link in span.links]
    for event in span.events:
        yield "event name", event.name
    for where, attributes in groups:
        for key, value in attributes.items():
            yield f"{where} name", key
            values = value if isinstance(value, (list, tuple)) else (value,)
            for entry in values:
                if isinstance(entry, str):
                    yield f"{where} {key}", entry


def span_leaks(span: ReadableSpan) -> list[str]:
    """Where an exported span carries personal data (empty when it is clean)."""
    from .evaluators import private_leaves  # the answer metric's scanner (no import cycle)

    leaks: list[str] = []
    for where, exported in _strings(span):
        text = _REDACTED_PAIR.sub("", exported)  # a redacted value is no longer personal data
        named = where.endswith(" name") and where != "event name"
        if named and exported not in EXPORTER_NAMES and denied_field(exported):
            leaks.append(f"{where}: {exported}")
            continue
        if contains_private_text(text):
            leaks.append(where)
            continue
        if exported[:1] in "{[":
            try:
                parsed = json.loads(exported)
            except ValueError:
                continue  # a truncated payload: its text was scanned above
            leaks += [f"{where} {path}" for path in private_leaves(parsed)]
    return leaks


def trace_privacy(spans: tuple[ReadableSpan, ...]) -> Score:
    """The share of exported spans free of policy identifiers and personal data."""
    from .evaluators import Score

    score = Score("trace_privacy")
    for span in spans:
        leaks = span_leaks(span)
        score.add(not leaks, f"span {span.name}: {leaks[:3]}")
    return score
