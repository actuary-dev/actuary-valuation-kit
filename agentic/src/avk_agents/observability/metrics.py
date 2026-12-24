"""Low-cardinality process metrics for plan §§12 and 14."""

from __future__ import annotations

from typing import Literal

from opentelemetry.metrics import Meter, get_meter

from avk_agents.schemas.plan import Verdict

type Server = Literal["actuarial-data", "valuation-engine", "methodology-docs", "sandbox"]
type ToolOutcome = Literal["success", "error", "timeout"]
type JobOutcome = Literal["completed", "failed", "cancelled"]


class Metrics:
    """Record tool and job timing and verdict counts without recording policy inputs (§14)."""

    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or get_meter("avk_agents")
        self._tool_calls = meter.create_counter("avk.agent.tool.calls", unit="{call}")
        self._tool_duration = meter.create_histogram("avk.agent.tool.duration", unit="s")
        self._job_duration = meter.create_histogram("avk.agent.job.duration", unit="s")
        self._audits = meter.create_counter("avk.agent.audit.verdicts", unit="{audit}")
        self._answer_duration = meter.create_histogram("avk.agent.answer.duration", unit="s")
        self._tokens = meter.create_counter("avk.agent.model.tokens", unit="{token}")

    def tool_call(self, server: Server, outcome: ToolOutcome, seconds: float) -> None:
        attrs = {"server": server, "outcome": outcome}
        self._tool_calls.add(1, attrs)
        self._tool_duration.record(seconds, attrs)

    def job(self, outcome: JobOutcome, seconds: float) -> None:
        self._job_duration.record(seconds, {"outcome": outcome})

    def audit(self, verdict: Verdict) -> None:
        self._audits.add(1, {"verdict": verdict})

    def answer(self, verdict: Verdict, seconds: float) -> None:
        self._answer_duration.record(seconds, {"verdict": verdict})

    def model_tokens(self, direction: Literal["input", "output"], tokens: int) -> None:
        self._tokens.add(tokens, {"direction": direction})
