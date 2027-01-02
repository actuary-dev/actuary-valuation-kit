"""HTTP contract between the agent service (`avk_agents.service`) and the web frontend.

`agentic/docs/interfaces.md` lists the endpoints. The frontend's TypeScript types mirror these
models; `scripts/export_openapi.py` writes the OpenAPI document they are checked against.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from .engine import CapabilityMatrix
from .plan import (
    AnswerRecord,
    ApprovalRecord,
    AuditReport,
    Draft,
    Finding,
    Plan,
    TaskResult,
    ThreadStatus,
    Verdict,
)
from .provenance import EvidenceItem, Frozen
from .selection import BoundSelection, RunSelection

EventKind = Literal[
    "status",
    "node_started",
    "node_finished",
    "scope",
    "plan",
    "tool_call",
    "tool_result",
    "evidence",
    "finding",
    "job",
    "interrupt",
    "audit",
    "draft",
    "answer",
    "error",
]
InterruptKind = Literal[
    "clarify_scope", "approve_compute", "approve_override", "release_answer", "job_running"
]


class AskRequest(Frozen):
    selection: RunSelection | None = None
    question: str = Field(min_length=3, max_length=2000)
    thread_id: str | None = None  # continue a thread; None starts one
    tags: tuple[str, ...] = ()  # e.g. "external" forces the release interrupt


class StudioRun(Frozen):
    name: str
    reason: str  # one sentence for the person who made the run


class StudioRuns(Frozen):
    """The finished runs of the Studio around the service that the agents do not read."""

    left_out: tuple[StudioRun, ...] = ()
    reading: bool = False  # older runs are still being read


class ThreadSummary(Frozen):
    thread_id: str
    question: str
    status: ThreadStatus
    verdict: Verdict | None = None
    created_at: datetime
    updated_at: datetime
    user_id: str


class ThreadEvent(Frozen):
    seq: int  # per-thread, strictly increasing; SSE id
    thread_id: str
    at: datetime
    kind: EventKind
    node: str | None = None
    message: str  # short human text, no figures outside evidence ids
    payload: dict[str, Any] = {}


class PendingInterrupt(Frozen):
    interrupt_id: str
    thread_id: str
    kind: InterruptKind
    title: str
    payload: dict[str, Any]  # interpretations, spec diff, cost estimate, audit report, ...
    allowed_decisions: tuple[str, ...]
    required_role: Literal["requester", "reviewer"] = "requester"
    created_at: datetime


class ResumeRequest(Frozen):
    interrupt_id: str
    decision: Literal["approve", "edit", "reject", "release", "return_for_rework", "choice"]
    value: dict[str, Any] = {}  # choice text, edited spec, note
    note: str | None = None


class RevokeRequest(Frozen):
    note: str | None = None


class JobView(Frozen):
    job_id: str
    task_id: str | None
    state: str
    stage: str | None
    run_ids: tuple[str, ...]
    elapsed_seconds: float
    estimate_seconds: float | None = None
    error: str | None = None


class ThreadView(Frozen):
    reason: str | None = None
    selection: BoundSelection | None = None
    summary: ThreadSummary
    scope: dict[str, Any] = {}
    plan: Plan | None = None
    task_results: tuple[TaskResult, ...] = ()
    findings: tuple[Finding, ...] = ()
    evidence: tuple[EvidenceItem, ...] = ()
    approvals: tuple[ApprovalRecord, ...] = ()
    jobs: tuple[JobView, ...] = ()
    draft: Draft | None = None
    audit: AuditReport | None = None
    answer: AnswerRecord | None = None
    pending: tuple[PendingInterrupt, ...] = ()


class ServerInfo(Frozen):
    name: str  # actuarial-data, valuation-engine, methodology-docs
    version: str
    tools: tuple[str, ...]
    transport: Literal["in_process", "stdio", "http"]


class ServiceInfo(Frozen):
    workspace_id: str
    version: str
    engine_version: str
    engine_build: str | None
    model_provider: Literal["anthropic", "offline"]
    models: dict[str, str]  # tier -> model id
    servers: tuple[ServerInfo, ...]
    runs: int
    capabilities: CapabilityMatrix | None = None
    user: dict[str, Any] = {}
