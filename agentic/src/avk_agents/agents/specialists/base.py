"""What every specialist shares (plan sections 8.3 and 8.4).

A specialist runs one plan task. The dispatcher sends it a `TaskPacket`: the task, the scope, the
evidence and findings gathered so far, and the compute requests of the current attempt. The
specialist answers with findings (claims whose figures are evidence placeholders), the evidence
it gathered, and possibly compute requests that the approval gate must clear first. A task with
compute runs twice: once to prepare its request, and once more, after the job completes, to
analyse the runs it produced. It never submits a job itself; it never resubmits one.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any, TypedDict

from pydantic import BaseModel

from avk_agents.agents.context import NodeRun
from avk_agents.agents.facts import Facts, merge_facts
from avk_agents.agents.state import ComputeRequest, Scope, task_key
from avk_agents.agents.text import assert_no_free_digits, evidence_ids
from avk_agents.agents.tools import DATA, DOCS, ENGINE
from avk_agents.schemas.docs import Passage
from avk_agents.schemas.engine import JobTicket
from avk_agents.schemas.plan import ApprovalRecord, Finding, PlanTask, TaskResult
from avk_agents.schemas.provenance import EvidenceItem, canonical_json, sha256_hex

TERMINAL_COMPUTE = ("completed", "failed", "rejected")


class TaskPacket(TypedDict):
    """The `Send` payload for one specialist run (plan 8.4)."""

    thread_id: str
    question: str
    attempt: int
    task: PlanTask
    scope: Scope
    user: dict[str, Any]
    evidence: dict[str, EvidenceItem]
    passages: dict[str, Passage]
    findings: list[Finding]
    compute: dict[str, ComputeRequest]
    previous: TaskResult | None  # this task's result so far (a compute task's first run)
    tool_calls: int
    model_seconds: float
    events_seq: int


def request_sha256(tool: str, request: Mapping[str, Any]) -> str:
    """The digest an approval for a composite submission binds to (interfaces.md 5.2)."""
    return sha256_hex(canonical_json({"tool": tool, "request": dict(request)}))


class Work:
    """One specialist run: guarded tool calls, findings and compute requests."""

    def __init__(self, packet: TaskPacket, run: NodeRun) -> None:
        self.packet = packet
        self.run = run
        self.task: PlanTask = packet["task"]
        self.attempt = packet["attempt"]
        self.scope: Scope = packet["scope"]
        self.product = self.task.inputs.get("product", "")
        self.ctx = run.tools(task_id=self.task.id)
        self.findings: list[Finding] = []
        self.requests: list[ComputeRequest] = []
        self.approvals: list[ApprovalRecord] = []
        self.status: str = "done"
        self.error: str | None = None
        self.facts: Facts = {}  # audit facts only this recipe knows (agents/facts.py)
        previous = packet.get("previous")
        # Finding numbers continue across a compute task's two runs.
        self._number = len(previous.finding_ids) if previous is not None else 0

    # Tools ------------------------------------------------------------------------------

    def fact(self, fragment: Facts) -> None:
        """Record a fact for the audit gate, from a trusted result this recipe read."""
        self.facts = merge_facts(self.facts, fragment)

    async def call(self, server: str, tool: str, **arguments: Any) -> Any:
        return await self.run.call(self.ctx, server, tool, arguments)

    async def data(self, tool: str, **arguments: Any) -> Any:
        return await self.call(DATA, tool, **arguments)

    async def engine(self, tool: str, **arguments: Any) -> Any:
        return await self.call(ENGINE, tool, **arguments)

    async def docs(self, tool: str, **arguments: Any) -> Any:
        """A methodology-docs call; a search is pinned to the runs' commit (`docs_commit`)."""
        if tool == "search_methodology" and arguments.get("commit") is None:
            arguments.pop("commit", None)
            if (pinned := self.docs_commit()) is not None:
                arguments["commit"] = pinned
        return await self.call(DOCS, tool, **arguments)

    # Scope and evidence -------------------------------------------------------------------

    def role(self, name: str) -> str | None:
        """The run id for one of the task's input roles, e.g. "opening" -> opening valuation."""
        role = self.task.inputs.get(name, name)
        return self.scope.get("run_ids", {}).get(f"{self.product}:{role}")

    def docs_commit(self) -> str | None:
        """The engine commit of this product's runs in scope, when they share one.

        A10 accepts a versioned methodology passage only at the source revision of the runs it
        explains, so the methodology search is pinned to it rather than to the checkout's HEAD.
        """
        commits = self.scope.get("commits", {})
        found = {
            commits[run]
            for key, run in self.scope.get("run_ids", {}).items()
            if key.startswith(f"{self.product}:") and run in commits
        }
        return found.pop() if len(found) == 1 else None

    def date(self, name: str) -> str | None:
        role = self.task.inputs.get(name, name)
        return self.scope.get("dates", {}).get(f"{self.product}:{role}")

    @property
    def evidence(self) -> dict[str, EvidenceItem]:
        return {**self.packet["evidence"], **self.ctx.evidence}

    def label(self, measure: str) -> str:
        semantic = self.run.runtime.semantic
        if measure in semantic.measures:
            return semantic.measures[measure].label
        return measure

    # Findings -----------------------------------------------------------------------------

    def finding(
        self,
        statement: str,
        *,
        items: tuple[EvidenceItem | None, ...] = (),
        citations: tuple[str, ...] = (),
        kind: str = "movement",
        direction: str | None = None,
        rank: int | None = None,
        topic: str | None = None,
        ruled_out: bool = False,
        lint: bool = True,
    ) -> Finding:
        """Record a claim. Offline templates are linted for free digits here; a language
        model's statements are left to the audit gate (A1), which rejects them there."""
        if lint:
            assert_no_free_digits(statement, f"finding of {self.task.id}")
        self._number += 1
        finding_id = f"f{self.attempt}-{self.task.id}-{self._number}"
        if topic:
            finding_id += f"-{topic}"
        if ruled_out:
            finding_id += "-ruled-out"
        ids = list(evidence_ids(statement))
        ids += [item.evidence_id for item in items if item is not None]
        finding = Finding.model_validate(
            {
                "finding_id": finding_id,
                "task_id": self.task.id,
                "agent": self.task.agent,
                "statement": statement,
                "evidence_ids": tuple(dict.fromkeys(ids)),
                "citations": tuple(dict.fromkeys(citations)),
                "kind": kind,
                "direction": direction,
                "rank": rank,
            }
        )
        self.findings.append(finding)
        return finding

    def caveat(self, statement: str, *, topic: str | None = None, lint: bool = True) -> Finding:
        return self.finding(statement, kind="caveat", topic=topic, lint=lint)

    # Compute ------------------------------------------------------------------------------

    def my_compute(self) -> list[ComputeRequest]:
        prefix = f"{self.attempt}:{self.task.id}:"
        return sorted(
            (r for key, r in self.packet["compute"].items() if key.startswith(prefix)),
            key=lambda r: r.request_id,
        )

    def compute_of(self, task_id: str) -> list[ComputeRequest]:
        prefix = f"{self.attempt}:{task_id}:"
        return sorted(
            (r for key, r in self.packet["compute"].items() if key.startswith(prefix)),
            key=lambda r: r.request_id,
        )

    async def request_compute(
        self,
        tool: str,
        request: BaseModel,
        purpose: str,
        *,
        override_detail: Mapping[str, Any] | None = None,
    ) -> ComputeRequest:
        """Prepare a submission for the approval gate (plan 8.5); nothing runs without approval.

        The submission is first made without a token: the server parks it as
        `awaiting_approval` with its cost estimate when approval is required (P5), or queues it
        when the compute class is light and needs none.
        """
        payload = request.model_dump(mode="json")
        digest = request_sha256(tool, payload)
        number = len(self.my_compute()) + len(self.requests) + 1
        request_id = f"{self.attempt}:{self.task.id}:{number}"
        for earlier in self.packet["compute"].values():
            if earlier.spec_sha256 == digest and earlier.status == "completed":
                # An earlier attempt already ran exactly this request: reuse it, never resubmit.
                reused = earlier.model_copy(
                    update={"request_id": request_id, "task_id": self.task.id}
                )
                self.requests.append(reused)
                self.status = "awaiting_job"
                return reused
        argument = "spec" if tool in ("submit_run", "submit_cohort_rerun") else "request"
        ticket: JobTicket = await self.engine(tool, **{argument: payload}, purpose=purpose)
        override = bool(override_detail)
        requires = ticket.estimate.requires_approval_by
        if override:
            requires = "reviewer"
        common: dict[str, Any] = {
            "request_id": request_id,
            "task_id": self.task.id,
            "agent": self.task.agent,
            "tool": tool,
            "request": payload,
            "purpose": purpose,
            "spec_sha256": digest,
            "estimate": ticket.estimate,
            "requires_approval_by": requires,
            "override": override,
            "override_detail": dict(override_detail or {}),
            "run_ids": ticket.run_ids,
        }
        if ticket.state == "awaiting_approval" or override:
            compute = ComputeRequest.model_validate({**common, "status": "pending_approval"})
        elif ticket.state in ("failed", "cancelled", "timed_out"):
            compute = ComputeRequest.model_validate(
                {
                    **common,
                    "status": "failed",
                    "job_id": ticket.job_id,
                    "job_state": ticket.state,
                    "error": f"job {ticket.state} at submission",
                }
            )
        else:
            compute = ComputeRequest.model_validate(
                {
                    **common,
                    "status": "submitted",
                    "job_id": ticket.job_id,
                    "job_state": ticket.state,
                }
            )
        self.requests.append(compute)
        self.status = "awaiting_job"
        self.run.emit(
            "job",
            f"compute requested by {self.task.id}: {tool}",
            {
                "task_id": self.task.id,
                "request_id": compute.request_id,
                "status": compute.status,
                "requires_approval_by": requires,
            },
        )
        return compute

    # Result -------------------------------------------------------------------------------

    def fail(self, error: str) -> None:
        self.status = "failed"
        self.error = error

    def update(self) -> dict[str, Any]:
        status = self.status
        if status == "done" and any(r.status not in TERMINAL_COMPUTE for r in self.requests):
            status = "awaiting_job"
        previous = self.packet.get("previous")
        earlier_findings = previous.finding_ids if previous is not None else ()
        earlier_evidence = previous.evidence_ids if previous is not None else ()
        earlier_jobs = previous.job_ids if previous is not None else ()
        earlier_calls = previous.tool_calls if previous is not None else 0
        result = TaskResult.model_validate(
            {
                "task_id": self.task.id,
                "agent": self.task.agent,
                "status": status,
                "evidence_ids": tuple(dict.fromkeys((*earlier_evidence, *self.ctx.evidence))),
                "finding_ids": tuple(
                    dict.fromkeys((*earlier_findings, *(f.finding_id for f in self.findings)))
                ),
                "tool_calls": earlier_calls + self.ctx.calls,
                "error": self.error,
                "job_ids": tuple(
                    dict.fromkeys((*earlier_jobs, *(r.job_id for r in self.requests if r.job_id)))
                ),
            }
        )
        return self.run.update(
            task_state={task_key(self.attempt, self.task.id): result},
            task_results=[result],
            findings=list(self.findings),
            evidence=dict(self.ctx.evidence),
            passages=dict(self.ctx.passages),
            compute={r.request_id: r for r in self.requests},
            approvals=list(self.approvals),
            audit_facts=self.facts,
        )


Recipe = Callable[[Work], Awaitable[None]]
