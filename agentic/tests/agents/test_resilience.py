"""Failure paths: audit re-plans, a real audit failure, a crash mid-job, the fan-out, the budget
and refusal (plan sections 8.1 to 8.6)."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from avk_agents.agents.checkpoint import memory_checkpointer
from avk_agents.agents.fixtures.world import ENGINE, DemoWorld, WorldGateway, WorldRun
from avk_agents.agents.gateway import SimulatedCrash
from avk_agents.agents.graph import build_graph
from avk_agents.agents.runtime import Budget
from avk_agents.governance.audit import AuditScope, Verifier
from avk_agents.schemas.docs import Passage
from avk_agents.schemas.plan import AuditCheck, AuditReport, Draft, Finding
from avk_agents.schemas.provenance import EvidenceItem

from . import support

pytestmark = pytest.mark.integration


@dataclass
class FailingAuditor:
    """Always fails A3, as a stale source would; records what it was asked to audit."""

    scopes: list[AuditScope] = field(default_factory=list)

    async def __call__(
        self,
        draft: Draft,
        findings: Sequence[Finding],
        evidence: Mapping[str, EvidenceItem],
        passages: Mapping[str, Passage],
        verifier: Verifier,
        scope: AuditScope | Mapping[str, object],
        attempt: int = 1,
        *,
        critic: Any = None,
    ) -> AuditReport:
        assert isinstance(scope, AuditScope)
        self.scopes.append(scope)
        failed = AuditCheck(check="A3", passed=False, detail="refetch mismatch", offending=("x",))
        return AuditReport(verdict="fail", checks=(failed,), attempt=attempt)


def test_audit_failure_replans_twice_then_insufficient_evidence(tmp_path: Path) -> None:
    auditor = FailingAuditor()
    rt = support.runtime(tmp_path, auditor=auditor, budget=Budget(max_tool_calls=400))
    outcome = asyncio.run(support.ask(rt, support.Q2))
    # Attempt one fails, then two re-plans fail: three audits, then the ending.
    assert len(auditor.scopes) == 3 and outcome.state["attempts"] == 3
    assert outcome.status == "insufficient_evidence"
    assert "did not pass its checks, also after two new attempts" in outcome.state["reason"]
    assert "### What would be needed" in outcome.state["markdown"]
    assert "A3: refetch mismatch" in outcome.state["markdown"]
    # An A3 failure means the figures are unverified: none is shown.
    assert "[figure withheld]" in outcome.state["markdown"]
    (record,) = rt.ledger.answers("thread-1")
    assert record.status == "insufficient_evidence" and record.verdict == "fail"


class DriftingWorld(DemoWorld):
    """The source changes after the first read: every later read is 1,000 higher."""

    def __post_init__(self) -> None:
        super().__post_init__()
        self.reads: set[tuple[str, str]] = set()

    def _value(self, world_run: WorldRun, measure: str) -> float | None:
        value = super()._value(world_run, measure)
        key = (world_run.ref.run_id, measure)
        if value is None:
            return None
        if key in self.reads:
            return value + 1_000.0
        self.reads.add(key)
        return value


def test_real_audit_rejects_a_drifted_source(tmp_path: Path) -> None:
    """The verifier re-reads each source; a moved value fails A3 in the real audit gate."""
    rt = support.runtime(tmp_path, WorldGateway(DriftingWorld()))
    rt.max_audit_replans = 0
    outcome = asyncio.run(support.ask(rt, support.Q2))
    report = outcome.state["audit"]
    failed = {c.check for c in report.checks if not c.passed}
    assert "A3" in failed
    assert outcome.status == "insufficient_evidence"
    assert "400,000.00" not in outcome.state["markdown"]


class CrashingGateway(WorldGateway):
    """Raises SimulatedCrash (not a tool error) on the n-th call of one tool."""

    def __init__(self, world: DemoWorld, crash: tuple[str, str, int]) -> None:
        super().__init__(world)
        self.crash: tuple[str, str, int] | None = crash
        self.counts: dict[tuple[str, str], int] = {}

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any:
        key = (server, tool)
        self.counts[key] = self.counts.get(key, 0) + 1
        if self.crash is not None and self.crash == (server, tool, self.counts[key]):
            self.crash = None
            raise SimulatedCrash(f"{server}/{tool}")
        return await super().call(server, tool, arguments)


def test_job_waiter_resumes_after_a_crash_without_resubmitting(tmp_path: Path) -> None:
    """The process dies during the first wait_job poll. A new run of the same thread with the
    same checkpointer polls the same job and never submits it again."""
    gateway = CrashingGateway(DemoWorld(), (ENGINE, "wait_job", 1))
    rt = support.runtime(tmp_path, gateway)
    graph = build_graph(memory_checkpointer())
    with pytest.raises(SimulatedCrash):
        asyncio.run(support.ask(rt, support.Q1, graph=graph))
    submitted = [c for c in gateway.recorded if c.tool == "submit_aoc"]
    assert [bool(c.arguments.get("approval_token")) for c in submitted] == [False, True]

    async def resume() -> dict[str, Any]:
        config = {"configurable": {"thread_id": "thread-1"}, "recursion_limit": 200}
        result: dict[str, Any] = await graph.ainvoke(None, config, context=rt)
        return result

    state = asyncio.run(resume())
    assert state["status"] == "answered"
    submitted = [c for c in gateway.recorded if c.tool == "submit_aoc"]
    assert [bool(c.arguments.get("approval_token")) for c in submitted] == [False, True]
    assert len(gateway.world.jobs) == 1
    # Poll one crashed before reaching the world; polls two and three ran (projecting, done).
    (job,) = gateway.world.jobs.values()
    assert job.polls == 2


def test_independent_tasks_fan_out_in_one_step(tmp_path: Path) -> None:
    """Q2's four first tasks have no dependencies: one superstep runs them together (Send)."""
    graph = build_graph(memory_checkpointer())
    rt = support.runtime(tmp_path)
    outcome = asyncio.run(support.ask(rt, support.Q2, graph=graph))
    assert outcome.status == "answered"

    async def history() -> list[tuple[str, ...]]:
        config = {"configurable": {"thread_id": "thread-1"}}
        return [snapshot.next async for snapshot in graph.aget_state_history(config)]

    steps = asyncio.run(history())
    specialists = {"aoc", "cross_basis", "sensitivity", "data_analyst", "methodology"}
    widest = max(steps, key=lambda nodes: sum(node in specialists for node in nodes))
    assert sorted(widest) == ["cross_basis", "cross_basis", "data_analyst", "methodology"]


def test_budget_exhaustion_ends_with_insufficient_evidence(tmp_path: Path) -> None:
    rt = support.runtime(tmp_path, budget=Budget(max_tool_calls=12))
    outcome = asyncio.run(support.ask(rt, support.Q1))
    assert outcome.status == "insufficient_evidence"
    assert "budget" in outcome.state["reason"]
    assert outcome.state["tool_calls"] <= 12
    (record,) = rt.ledger.answers("thread-1")
    assert record.status == "insufficient_evidence"


def test_refusal_makes_no_tool_call(tmp_path: Path) -> None:
    gateway = WorldGateway(DemoWorld())
    rt = support.runtime(tmp_path, gateway)
    outcome = asyncio.run(
        support.ask(rt, "List the policy numbers of the unit-linked policyholders")
    )
    assert outcome.status == "refused"
    assert outcome.state["markdown"].startswith("**Refused.**")
    assert not gateway.recorded
    (record,) = rt.ledger.answers("thread-1")
    assert record.status == "refused" and record.draft is None
