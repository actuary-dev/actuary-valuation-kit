"""OTLP/HTTP JSON trace export for plan §12.

The wire format is specified at https://opentelemetry.io/docs/specs/otlp/#otlphttp.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import unquote
from urllib.request import Request, urlopen

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.trace import SpanContext
from opentelemetry.util.types import Attributes, AttributeValue


def _value(value: AttributeValue) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, str):
        return {"stringValue": value}
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        return {"intValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    if isinstance(value, bytes):
        raise ValueError("Binary attributes must be redacted before export")
    if isinstance(value, Mapping):
        return {"kvlistValue": {"values": _attributes(value)}}
    return {"arrayValue": {"values": [_value(entry) for entry in value]}}


def _attributes(attributes: Attributes) -> list[dict[str, Any]]:
    return [{"key": key, "value": _value(value)} for key, value in (attributes or {}).items()]


def _ids(context: SpanContext) -> dict[str, str]:
    return {"traceId": f"{context.trace_id:032x}", "spanId": f"{context.span_id:016x}"}


def _envelope(span: ReadableSpan) -> dict[str, Any]:
    context = span.get_span_context()
    if context is None or span.start_time is None or span.end_time is None:
        raise ValueError("OTLP export requires a finished span with context")
    body = {
        **_ids(context),
        "name": span.name,
        "kind": span.kind.value + 1,
        "flags": int(context.trace_flags),
        "startTimeUnixNano": str(span.start_time),
        "endTimeUnixNano": str(span.end_time),
        "attributes": _attributes(span.attributes),
        "events": [
            {
                "name": event.name,
                "timeUnixNano": str(event.timestamp),
                "attributes": _attributes(event.attributes),
            }
            for event in span.events
        ],
        "links": [
            {**_ids(link.context), "attributes": _attributes(link.attributes)}
            for link in span.links
        ],
        "status": {"code": span.status.status_code.value, "message": span.status.description or ""},
    }
    if span.parent is not None:
        body["parentSpanId"] = f"{span.parent.span_id:016x}"
    instrumentation = span.instrumentation_scope
    scope = (
        {
            "name": instrumentation.name,
            "version": instrumentation.version or "",
            "attributes": _attributes(instrumentation.attributes),
        }
        if instrumentation
        else {}
    )
    return {
        "resource": {"attributes": _attributes(span.resource.attributes)},
        "scopeSpans": [{"scope": scope, "spans": [body]}],
    }


class OTLPHTTPExporter(SpanExporter):
    """OTLP/HTTP JSON sender for the batched, scrubbed SDK spans (plan §§12 and 15)."""

    def __init__(self, env: Mapping[str, str]) -> None:
        base = env.get("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318")
        self._url = env.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT") or base.rstrip("/") + "/v1/traces"
        self._timeout = float(
            env.get(
                "OTEL_EXPORTER_OTLP_TRACES_TIMEOUT", env.get("OTEL_EXPORTER_OTLP_TIMEOUT", "10")
            )
        )
        if self._timeout <= 0:
            raise ValueError("OTLP timeout must be positive")
        headers = env.get(
            "OTEL_EXPORTER_OTLP_TRACES_HEADERS", env.get("OTEL_EXPORTER_OTLP_HEADERS", "")
        )
        self._headers = {
            unquote(key.strip()): unquote(value.strip())
            for part in headers.split(",")
            if part.strip()
            for key, value in [part.split("=", 1)]
        }
        self._headers["Content-Type"] = "application/json"

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        if not spans:
            return SpanExportResult.SUCCESS
        try:
            payload = json.dumps(
                {"resourceSpans": [_envelope(span) for span in spans]}, allow_nan=False
            ).encode("utf-8")
            request = Request(self._url, payload, headers=self._headers, method="POST")
            with urlopen(request, timeout=self._timeout) as response:
                if response.status != 200:
                    return SpanExportResult.FAILURE
                result = response.read(4 * 1024 * 1024 + 1)
                if len(result) > 4 * 1024 * 1024:
                    return SpanExportResult.FAILURE
            partial = json.loads(result or "{}").get("partialSuccess") or {}
            if int(partial.get("rejectedSpans", 0)):
                return SpanExportResult.FAILURE
        except (OSError, ValueError, TypeError, AttributeError):
            return SpanExportResult.FAILURE
        return SpanExportResult.SUCCESS
