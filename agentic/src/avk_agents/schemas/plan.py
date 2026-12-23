"""Planning, findings, audit and answer records (plan sections 8.2, 8.5 and 8.6).

These cross the graph, the governance package, the service API and the frontend, so they live
here rather than in `avk_agents.agents`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from .decisions import DecisionReceipt
from .provenance import Frozen, Sha256

AgentName = Literal["aoc", "cross_basis", "sensitivity", "data_analyst", "methodology"]
ComputeClass = Literal["none", "light", "standard", "heavy"]
CheckId = Literal["A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9", "A10", "critic"]
Verdict = Literal["pass", "qualified", "fail"]
ThreadStatus = Literal[
    "running", "awaiting_human", "answered", "insufficient_evidence", "refused", "failed"
]


class PlanTask(Frozen):
    id: str = Field(pattern=r"^t[0-9]{1,2}$")
    agent: AgentName
    objective: str
    inputs: dict[str, str] = {}  # scope keys and evidence ids it consumes
    depends_on: tuple[str, ...] = ()
    compute: ComputeClass = "none"
    expected_evidence: tuple[str, ...] = ()  # semantic measures it must return


class Plan(Frozen):
    interpretation: str
    tasks: tuple[PlanTask, ...] = Field(min_length=1, max_length=12)
    stop_conditions: tuple[str, ...] = ()


class Finding(Frozen):
    """A claim. Numbers appear only as evidence ids; `statement` uses {{E:...}} placeholders."""

    finding_id: str
    task_id: str
    agent: AgentName
    statement: str
    evidence_ids: tuple[str, ...] = ()
    citations: tuple[str, ...] = ()  # passage ids
    kind: Literal[
        "movement", "driver", "identity", "mechanism", "asymmetry", "definition", "caveat"
    ] = "movement"
    direction: Literal["increase", "decrease", "none"] | None = None
    rank: int | None = None  # for driver findings: 1 is the primary driver


class TaskResult(Frozen):
    task_id: str
    agent: AgentName
    status: Literal["done", "failed", "skipped", "awaiting_job"]
    evidence_ids: tuple[str, ...] = ()
    finding_ids: tuple[str, ...] = ()
    tool_calls: int = 0
    error: str | None = None
    job_ids: tuple[str, ...] = ()


class ApprovalRecord(Frozen):
    interrupt: Literal["clarify_scope", "approve_compute", "approve_override", "release_answer"]
    decision: Literal["approve", "edit", "reject", "release", "return_for_rework", "choice"]
    decided_by: str
    role: str
    decided_at: datetime
    spec_sha256: str | None = None
    approval_token: str | None = None  # signed, bound to spec hash and user (jobs/approvals.py)
    note: str | None = None
    decision_id: str | None = None
    requester: str | None = None
    expires_at: datetime | None = None
    receipts: tuple[DecisionReceipt, ...] = ()


class AuditCheck(Frozen):
    check: CheckId
    passed: bool
    detail: str
    offending: tuple[str, ...] = ()  # tokens, evidence ids or citations that failed


class AuditReport(Frozen):
    verdict: Verdict
    checks: tuple[AuditCheck, ...]
    caveats: tuple[str, ...] = ()
    attempt: int = 1
    render_sha256: Sha256 | None = None  # audited draft and visible evidence/citation snapshot


class Draft(Frozen):
    """Narrative with {{E:ev_...|fmt}} placeholders and [[C:ps_...]] citations, no free digits."""

    markdown: str
    finding_ids: tuple[str, ...] = ()
    caveats: tuple[str, ...] = ()


class EvidenceAppendixRow(Frozen):
    evidence_id: str
    label: str
    formatted: str
    run_ids: tuple[str, ...]
    templates: tuple[str, ...] = ()
    valuation_dates: tuple[str, ...] = ()
    assumption_sets: tuple[str, ...] = ()
    engine_versions: tuple[str, ...] = ()
    kernel_identities: tuple[str, ...] = ()  # first 16 hex
    query_or_function: str
    source_digests: tuple[str, ...] = ()


class AnswerRecord(Frozen):
    """The immutable record of a released answer (governance/answer_record.py)."""

    answer_id: str
    thread_id: str
    question: str
    user_id: str
    status: ThreadStatus
    verdict: Verdict | None
    markdown: str  # rendered answer, numbers filled by the renderer
    draft_sha256: str
    draft: Draft | None = None  # the audited template retained for replay
    evidence_ids: tuple[str, ...]
    appendix: tuple[EvidenceAppendixRow, ...]
    citations: tuple[str, ...]
    approvals: tuple[ApprovalRecord, ...]
    audit: AuditReport | None
    prompt_hashes: dict[str, str] = {}  # prompt file -> sha256
    models: dict[str, str] = {}  # tier -> model id ("offline" for the deterministic planner)
    tool_versions: dict[str, str] = {}
    created_at: datetime
    extra: dict[str, Any] = {}
