"""R9 telemetry tests with no network."""

import json
from io import BytesIO
from urllib.request import Request

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from avk_agents.observability.tracing import configure_tracing


def test_off_by_default() -> None:
    exporter = InMemorySpanExporter()
    assert configure_tracing(environ={}, exporter=exporter) is None


def test_exported_spans_are_redacted() -> None:
    exporter = InMemorySpanExporter()
    provider = configure_tracing(environ={"AVK_AGENTS_TRACING": "console"}, exporter=exporter)
    assert provider is not None
    with provider.get_tracer("wp5").start_as_current_span("policy number ABC123456") as span:
        span.set_attribute("policy_number", "SECRET")
        span.set_attribute("duration_ms", 12)
        span.set_attribute("custom", {"policy_id": "SECRET_ID", "tag": "ok"})
        span.set_attribute("entries", ({"date_of_birth": "2001-02-03"},))
        span.set_attribute("opaque", b"DOB: 2001-02-03")
        span.set_attribute("input.value", "Some Invented Person")
        span.add_event("lookup", {"message": "Please check user@example.test"})
        span.record_exception(RuntimeError("DOB: 1990-01-01"))
    spans = exporter.get_finished_spans()
    provider.shutdown()
    [stored] = spans
    rendered = stored.to_json()
    for secret in (
        "ABC123456",
        "SECRET",
        "user@example.test",
        "1990-01-01",
        "2001-02-03",
        "Some Invented Person",
    ):
        assert secret not in rendered
    assert stored.attributes is not None
    assert stored.attributes["duration_ms"] == 12
    assert stored.attributes["custom"] == {"tag": "ok"}


def test_otlp_http_envelope_is_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Request] = []

    class Response(BytesIO):
        status = 200

    def receive(request: Request, *, timeout: float) -> Response:
        assert timeout == 10
        calls.append(request)
        return Response(b"{}")

    monkeypatch.setattr("avk_agents.observability._otlp.urlopen", receive)
    provider = configure_tracing(
        environ={
            "AVK_AGENTS_TRACING": "otlp",
            "OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector.invalid",
        }
    )
    assert provider is not None
    with provider.get_tracer("wp5").start_as_current_span(
        "check", attributes={"custom": {"policy_number": "HIDDEN", "opaque": b"HIDDEN"}, "rows": 10}
    ):
        pass
    assert provider.force_flush()
    provider.shutdown()
    [request] = calls
    assert request.full_url == "http://collector.invalid/v1/traces"
    assert request.get_header("Content-type") == "application/json"
    payload = request.data
    assert isinstance(payload, bytes) and b"HIDDEN" not in payload
    body = json.loads(payload)
    [span] = body["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert len(span["traceId"]) == 32
    attributes = {attribute["key"]: attribute["value"] for attribute in span["attributes"]}
    assert attributes["rows"] == {"intValue": "10"}
    assert attributes["custom"] == {
        "kvlistValue": {"values": [{"key": "opaque", "value": {"stringValue": "[REDACTED]"}}]}
    }
