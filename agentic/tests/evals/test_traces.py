"""Exported-trace privacy (plan sections 12, 14 and 15 R9): the scan finds personal data in spans
a plain exporter would send, and finds none once the service's redacting pipeline exported them.
No network: every exporter here is in memory."""

from __future__ import annotations

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from avk_agents.evals.traces import TraceRecorder, span_leaks, trace_privacy

ROWS = {"rows": [{"policy_number": "UL000123", "reserve": 10.0}]}


def _plain(attributes: dict[str, str]) -> InMemorySpanExporter:
    """Spans exported with no redaction at all, as a misconfigured collector would get them."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    with provider.get_tracer("test").start_as_current_span("execute_tool data/query") as span:
        for key, value in attributes.items():
            span.set_attribute(key, value)
    return exporter


def test_the_scan_finds_what_an_unredacted_exporter_sends() -> None:
    exporter = _plain(
        {
            "output.value": '{"rows": [{"policy_number": "UL000123"}]}',  # a policy id
            "avk.note": "write to someone@example.org",  # an e-mail address
            "policy_number": "UL000123",  # a denied attribute name, and its value
            "avk.answer.markdown": "Reserves rose by 64,423,000.00.",  # clean
        }
    )
    (span,) = exporter.get_finished_spans()
    assert span_leaks(span) == [
        "attribute output.value",
        "attribute avk.note",
        "attribute name: policy_number",
        "attribute policy_number",
    ]
    score = trace_privacy((span,))
    assert (score.passed, score.total) == (0, 1)


def test_a_value_the_exporter_already_redacted_is_not_a_leak() -> None:
    (clean,) = _plain({"avk.answer.markdown": "holder name: [REDACTED]"}).get_finished_spans()
    (leaky,) = _plain({"avk.answer.markdown": "holder name: Jane Smith"}).get_finished_spans()
    assert span_leaks(clean) == []
    assert span_leaks(leaky) == ["attribute avk.answer.markdown"]


def test_the_redacting_pipeline_exports_clean_tool_spans() -> None:
    """Two tool calls carrying a policy id in their arguments and result: the payload and the
    acting user are dropped before export, so both spans are clean (2/2)."""
    recorder = TraceRecorder()
    recorder.tool_call("data", "query", {"policy_number": "UL000123"}, ROWS, "demo-analyst")
    recorder.tool_call("engine", "get_job", {"job_id": "job_1"}, {"state": "completed"}, None)
    spans = recorder.spans()
    assert [s.name for s in spans] == ["execute_tool data/query", "execute_tool engine/get_job"]
    exported = dict(spans[0].attributes or {})
    assert not {"input.value", "output.value", "enduser.id"} & set(exported)
    # A dotted name ending in `name` is on the denylist, so the tool's name goes too: the span
    # name and `avk.server` still say which tool ran.
    assert "gen_ai.tool.name" not in exported and exported["avk.server"] == "data"
    score = trace_privacy(spans)
    assert (score.passed, score.total) == (2, 2) and score.failures == []
