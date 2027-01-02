"""Graph state (plan section 8.2), plus passages, compute requests and the event counter.

Values are Pydantic models or plain JSON types, so the checkpointer can store them (see
`agents.checkpoint` for the serializer allowlist). Lists and dictionaries that parallel branches
write to have reducers: findings and task results append, and evidence, passages and compute
requests merge by id. Evidence ids are content-addressed, so the same id is the same value.

`task_state` is keyed `"<attempt>:<task id>"`: an audit-driven re-plan starts a new attempt
without erasing what earlier attempts found, and the current plan reads only its own keys.
"""

from __future__ import annotations

import operator
from datetime import datetime
from typing import Annotated, Any, Literal, TypedDict

from avk_agents.agents.facts import merge_facts
from avk_agents.schemas.decisions import RunStanding
from avk_agents.schemas.docs import Passage
from avk_agents.schemas.engine import CostEstimate
from avk_agents.schemas.plan import (
    ApprovalRecord,
    AuditReport,
    Draft,
    Finding,
    Plan,
    TaskResult,
    ThreadStatus,
)
from avk_agents.schemas.provenance import EvidenceItem, Frozen
from avk_agents.schemas.selection import BoundSelection

Family = Literal["movement_driver", "cross_basis", "asymmetry", "refuse", "unknown"]
ComputeStatus = Literal[
    "pending_approval", "approved", "rejected", "submitted", "completed", "failed"
]


def merge_evidence(
    a: dict[str, EvidenceItem], b: dict[str, EvidenceItem]
) -> dict[str, EvidenceItem]:
    """Content-addressed merge: an id already present keeps the item first recorded."""
    return {**b, **a}


def merge_dict(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Later writes win; used for state keyed by id that one branch owns at a time."""
    return {**a, **b}


def merge_origins(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """The first call that produced an evidence id stays its origin (for refetch)."""
    return {**b, **a}


def max_int(a: int, b: int) -> int:
    return max(a, b)


class Interpretation(Frozen):
    """One reading of an ambiguous question, offered by the clarify interrupt (plan 8.5)."""

    key: str
    label: str
    description: str
    default: bool = False
    scope: dict[str, Any] = {}  # scope keys this reading sets, e.g. {"option": "scr"}


class IntakeResult(Frozen):
    """What intake understood (plan 8.3): family, products, measure family and ambiguities."""

    family: Family
    products: tuple[str, ...] = ()
    measure_family: str | None = None  # reserving, be, bel, ifrs, capital, mc
    shock_family: str | None = None  # interest, lapse, mortality, expense, equity
    option: str | None = None  # cross-basis reading (plan 9.2): scr, own_funds, provisions
    read_only: bool = False  # the user asked for existing runs only
    ambiguity: str | None = None  # what is ambiguous, for the clarify card
    interpretations: tuple[Interpretation, ...] = ()
    chosen_label: str | None = None  # selected clarification label for the interpretation
    refusal: str | None = None  # why the question is refused
    notes: tuple[str, ...] = ()


class Scope(TypedDict, total=False):
    family: str
    products: list[str]
    measures: list[str]  # semantic keys, e.g. "ul.total_reserve"
    measure_family: str
    shock_family: str
    option: str
    read_only: bool
    run_digests: dict[str, str]
    selection_digests: dict[str, str]  # product -> digest of the pair used without a selection
    period: list[str]  # opening and closing valuation dates (ISO)
    run_ids: dict[str, str]  # "<product>:<role>" -> run, e.g. "UNIT_LINKED:closing_valuation"
    dates: dict[str, str]  # "<product>:<role>" -> valuation date (ISO)
    cases: dict[str, list[str]]  # "<product>:<role>" -> case names of a Sensitivities run
    commits: dict[str, str]  # run -> engine commit: methodology is cited at it (A10)
    premise: dict[str, str]  # basis -> direction the question asserts, e.g. {"ifrs17": "decrease"}
    interpretation: str  # stated assumptions about the question, shown to the user
    notes: list[str]  # comparability notes (A8) and other stated limits


class ComputeRequest(Frozen):
    """A `submit_*` call a specialist needs, held until the approval gate clears it (8.5)."""

    request_id: str  # "<attempt>:<task id>:<n>"
    task_id: str
    agent: str
    tool: Literal["submit_run", "submit_aoc", "submit_shock_ladder", "submit_cohort_rerun"]
    request: dict[str, Any]  # the RunSpec, AocRequest or ShockLadderRequest as JSON
    purpose: str
    spec_sha256: str | None  # validate_run_spec's resolved config digest
    estimate: CostEstimate | None
    requires_approval_by: Literal["none", "requester", "reviewer"] = "requester"
    override: bool = False  # assumption-set or parameter override (approve_override)
    override_detail: dict[str, Any] = {}
    status: ComputeStatus = "pending_approval"
    approval_token: str | None = None
    job_id: str | None = None
    job_state: str | None = None
    run_ids: tuple[str, ...] = ()
    completed_runs: tuple[dict[str, Any], ...] = ()  # RunRef JSON, in the job's order
    polls: int = 0
    error: str | None = None


class AnalysisState(TypedDict, total=False):
    thread_id: str
    question: str
    user: dict[str, Any]  # id, role, entitlements (never sent to tools as free text)
    tags: list[str]
    intake: IntakeResult | None
    clarifications: int
    selection: BoundSelection | None
    workspace_id: str | None
    run_cards: int
    run_choices: dict[str, str]
    scope: Scope
    plan: Plan | None
    plan_feedback: list[str]  # validator errors and failed audit checks, for the planner
    plan_rejections: int  # validator rejections of the current attempt
    task_results: Annotated[list[TaskResult], operator.add]
    task_state: Annotated[dict[str, TaskResult], merge_dict]
    evidence: Annotated[dict[str, EvidenceItem], merge_evidence]
    passages: Annotated[dict[str, Passage], merge_dict]
    findings: Annotated[list[Finding], operator.add]
    compute: Annotated[dict[str, ComputeRequest], merge_dict]
    jobs: Annotated[dict[str, str], merge_dict]  # task id -> job id
    approvals: Annotated[list[ApprovalRecord], operator.add]
    pending: dict[str, Any] | None  # the interrupt payload a waiting node will raise
    draft: Draft | None
    audit: AuditReport | None
    attempts: int  # planning attempts; an audit failure starts the next one
    status: ThreadStatus
    reason: str | None  # why the thread ended without an answer
    withhold: bool  # the compared runs no longer verify: no figure from them may be shown
    release_standing: dict[str, RunStanding]  # the cited runs, as the reviewer saw them
    release_refused: str | None  # why a released answer could not be recorded after all
    markdown: str | None  # the rendered answer
    answer_id: str | None
    released_at: datetime | None  # when the audited answer was released (answer id)
    tool_calls: Annotated[int, operator.add]
    model_seconds: Annotated[float, operator.add]
    events_seq: Annotated[int, max_int]
    audit_facts: Annotated[dict[str, Any], merge_facts]  # trusted facts for AuditScope
    evidence_origins: Annotated[dict[str, dict[str, Any]], merge_origins]  # id -> tool call


def task_key(attempt: int, task_id: str) -> str:
    return f"{attempt}:{task_id}"


def current_results(state: AnalysisState) -> dict[str, TaskResult]:
    """Task id -> latest result of the current attempt."""
    attempt = state.get("attempts", 1)
    prefix = f"{attempt}:"
    return {
        key[len(prefix) :]: result
        for key, result in state.get("task_state", {}).items()
        if key.startswith(prefix)
    }


def current_findings(state: AnalysisState) -> list[Finding]:
    """Findings recorded by the current attempt's tasks, in task-result order."""
    wanted: list[str] = []
    for result in current_results(state).values():
        wanted.extend(result.finding_ids)
    by_id = {finding.finding_id: finding for finding in state.get("findings", [])}
    return [by_id[finding_id] for finding_id in wanted if finding_id in by_id]


def initial_state(
    question: str,
    *,
    thread_id: str,
    user: dict[str, Any],
    tags: tuple[str, ...] = (),
    selection: BoundSelection | None = None,
    workspace_id: str | None = None,
) -> AnalysisState:
    """The input a new thread starts from."""
    return AnalysisState(
        thread_id=thread_id,
        question=question,
        user=dict(user),
        tags=list(tags),
        intake=None,
        clarifications=0,
        selection=selection,
        workspace_id=workspace_id,
        scope=Scope(),
        plan=None,
        plan_feedback=[],
        plan_rejections=0,
        task_results=[],
        task_state={},
        evidence={},
        passages={},
        findings=[],
        compute={},
        jobs={},
        approvals=[],
        pending=None,
        draft=None,
        audit=None,
        attempts=1,
        status="running",
        reason=None,
        withhold=False,
        release_standing={},
        release_refused=None,
        markdown=None,
        answer_id=None,
        tool_calls=0,
        model_seconds=0.0,
        events_seq=0,
    )
