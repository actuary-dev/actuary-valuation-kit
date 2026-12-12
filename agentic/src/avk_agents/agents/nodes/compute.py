"""The approval gate and the job waiter (plan sections 6.1, 8.4 and 8.5).

`approval_gate` prepares the card for the next request that needs approval: `approve_compute`,
or `approve_override` (reviewer only) when the request overrides parameters or assumptions. It
does nothing irreversible; `await_approval` raises the interrupt first and acts only on the
answer:

- approve: `issue_approval` (a signed token bound to the request digest and the user), then the
  submission with that token. The server re-checks the token, so a client that skips the graph
  cannot run compute (P5);
- edit: the edited request is validated and re-estimated, and the card is shown again for it;
- reject: nothing runs, and the task reports the limitation.

`job_waiter` calls `wait_job` (at most 25 seconds) once per job per pass and loops through the
checkpointer, so a crash or redeploy resumes waiting on the same job; it never resubmits. A job
estimated above five minutes moves the thread to `awaiting_human` (`job_running`) until a
notification resumes it.
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import BaseModel, ValidationError

from avk_agents.agents.context import NodeRun
from avk_agents.agents.gateway import ToolCallFailed, ToolContext
from avk_agents.agents.interrupts import answer, pending
from avk_agents.agents.nodes.dispatch import current_compute
from avk_agents.agents.runtime import AgentRuntime, BudgetExhausted
from avk_agents.agents.specialists.base import request_sha256
from avk_agents.agents.state import AnalysisState, ComputeRequest
from avk_agents.agents.tools import DATA, ENGINE
from avk_agents.schemas.engine import (
    AocRequest,
    JobStatus,
    JobTicket,
    RunSpec,
    ShockLadderRequest,
)
from avk_agents.schemas.plan import ApprovalRecord
from avk_agents.schemas.tools import AssumptionDiff

REVIEWER_ROLES = ("reviewer", "admin")
REQUEST_MODELS: dict[str, type[BaseModel]] = {
    "submit_run": RunSpec,
    "submit_cohort_rerun": RunSpec,
    "submit_aoc": AocRequest,
    "submit_shock_ladder": ShockLadderRequest,
}
FAILED_JOB_STATES = ("failed", "cancelled", "timed_out")


def _argument(tool: str) -> str:
    return "spec" if tool in ("submit_run", "submit_cohort_rerun") else "request"


def _spec_of(request: ComputeRequest) -> dict[str, Any]:
    body = request.request
    base = body.get("base", body)
    return dict(base) if isinstance(base, dict) else {}


async def card(
    run: NodeRun, ctx: ToolContext, request: ComputeRequest, note: str | None = None
) -> dict[str, Any]:
    """The approval card (plan 8.5): spec, estimate, cold-compile risk, overrides, purpose."""
    estimate = request.estimate.model_dump(mode="json") if request.estimate else None
    payload: dict[str, Any] = {
        "request_id": request.request_id,
        "task_id": request.task_id,
        "tool": request.tool,
        "spec": request.request,
        "spec_sha256": request.spec_sha256,
        "purpose": request.purpose,
        "estimate": estimate,
        "compute_class": request.estimate.compute_class if request.estimate else None,
        "cold_compile_risk": request.estimate.cold_compile_risk if request.estimate else None,
        "requires_approval_by": request.requires_approval_by,
        "run_ids": list(request.run_ids),
        "override": request.override_detail,
    }
    spec = _spec_of(request)
    if request.override and spec.get("assumption_set_id"):
        template_set = request.override_detail.get("template_assumption_set_id")
        if template_set:
            try:
                diff: AssumptionDiff = await run.call(
                    ctx,
                    DATA,
                    "diff_assumptions",
                    {"set_a": template_set, "set_b": spec["assumption_set_id"]},
                )
                payload["assumption_diff"] = diff.model_dump(mode="json")
            except ToolCallFailed as failed:
                payload["assumption_diff_error"] = failed.error.message
    if note:
        payload["note"] = note
    kind = "approve_override" if request.override else "approve_compute"
    reviewer = request.override or request.requires_approval_by == "reviewer"
    title = (
        f"Approve an override for {request.task_id}"
        if request.override
        else f"Approve compute for {request.task_id}"
    )
    return pending(
        kind,
        title,
        payload,
        ["approve", "edit", "reject"],
        thread_id=run.thread_id,
        key=f"{request.request_id}:{request.spec_sha256}",
        required_role="reviewer" if reviewer else "requester",
    )


async def approval_gate(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    run = NodeRun(state, runtime, "approval_gate")
    waiting = [r for r in current_compute(state) if r.status == "pending_approval"]
    if not waiting:
        return run.update(pending=None)
    try:
        value = await card(run, run.tools(task_id=waiting[0].task_id), waiting[0])
    except BudgetExhausted:
        return run.update(
            status="insufficient_evidence",
            reason="the question used its tool-call budget before approval",
        )
    run.emit("interrupt", value["title"], value)
    return run.update(pending=value, status="awaiting_human")


def route_gate(state: AnalysisState) -> str:
    if state.get("status") == "insufficient_evidence":
        return "finalise"
    return "await_approval" if state.get("pending") is not None else "join"


def _record(
    state: AnalysisState,
    run: NodeRun,
    kind: str,
    decision: str,
    reply: dict[str, Any],
    request: ComputeRequest,
    token: str | None = None,
) -> ApprovalRecord:
    user = reply["user"] or state.get("user", {})
    return ApprovalRecord.model_validate(
        {
            "interrupt": kind,
            "decision": decision,
            "decided_by": str(user.get("user_id") or user.get("id") or "unknown"),
            "role": str(user.get("role", "requester")),
            "decided_at": run.runtime.clock(),
            "spec_sha256": request.spec_sha256,
            "approval_token": token,
            "note": reply["note"],
        }
    )


async def await_approval(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    card_value = state["pending"]
    reply = answer(interrupt(card_value))  # nothing irreversible happens before this line
    run = NodeRun(state, runtime, "approval_gate")
    if card_value is None:
        return run.update(pending=None, status="running")
    request = state["compute"][card_value["payload"]["request_id"]]
    ctx = run.tools(task_id=request.task_id)
    kind = str(card_value["kind"])
    decision = reply["decision"]
    user = reply["user"] or state.get("user", {})
    role = str(user.get("role", "requester"))
    if decision not in ("approve", "edit", "reject"):
        run.emit("error", f"unknown decision {decision!r}; the card stays open")
        return run.update(pending=card_value, status="awaiting_human")
    if (
        decision != "reject"
        and card_value.get("required_role") == "reviewer"
        and role not in REVIEWER_ROLES
    ):
        run.emit(
            "error",
            "this approval needs the reviewer role; the card stays open",
            {"role": role, "interrupt_id": card_value["interrupt_id"]},
        )
        refused = dict(card_value)
        refused["payload"] = {
            **card_value["payload"],
            "note": "Only a reviewer can approve this request.",
        }
        return run.update(pending=refused, status="awaiting_human")
    try:
        if decision == "reject":
            rejected = request.model_copy(
                update={"status": "rejected", "error": reply["note"] or "rejected"}
            )
            run.emit(
                "job", f"compute rejected for {request.task_id}", {"request_id": request.request_id}
            )
            return run.update(
                compute={request.request_id: rejected},
                approvals=[_record(state, run, kind, "reject", reply, request)],
                pending=None,
                status="running",
            )
        if decision == "edit":
            return await _edit(state, run, ctx, request, reply, kind, card_value)
        # The issuance and the token-bearing resubmission follow a human decision on the card,
        # so they are outside the question's tool-call budget (plan 8.4, like job polls); the
        # specialist's own first submission, which created the request, was counted.
        approval: ApprovalRecord = await run.call(
            ctx,
            ENGINE,
            "issue_approval",
            {
                "spec_sha256": request.spec_sha256,
                "decision": "approve",
                "note": reply["note"] or f"approved for task {request.task_id}",
            },
            counted=False,
        )
        ticket: JobTicket = await run.call(
            ctx,
            ENGINE,
            request.tool,
            {
                _argument(request.tool): request.request,
                "purpose": request.purpose,
                "approval_token": approval.approval_token,
            },
            counted=False,
        )
    except BudgetExhausted:
        return run.update(
            status="insufficient_evidence",
            pending=None,
            reason="the question used its tool-call budget during approval",
        )
    except ToolCallFailed as failed:
        failed_request = request.model_copy(
            update={"status": "failed", "error": f"{failed.error.code}: {failed.error.message}"}
        )
        return run.update(
            compute={request.request_id: failed_request}, pending=None, status="running"
        )
    record = _record(state, run, kind, "approve", reply, request, approval.approval_token)
    if ticket.state == "awaiting_approval":
        updated = request.model_copy(
            update={"status": "failed", "error": "the server refused the approval token"}
        )
    elif ticket.state in FAILED_JOB_STATES:
        updated = request.model_copy(
            update={
                "status": "failed",
                "job_id": ticket.job_id,
                "job_state": ticket.state,
                "error": f"job {ticket.state}",
            }
        )
    else:
        updated = request.model_copy(
            update={
                "status": "submitted",
                "job_id": ticket.job_id,
                "job_state": ticket.state,
                "approval_token": approval.approval_token,
                "run_ids": ticket.run_ids,
            }
        )
    run.emit(
        "job",
        f"submitted {request.tool} for {request.task_id}",
        {"request_id": request.request_id, "job_id": ticket.job_id, "state": ticket.state},
    )
    return run.update(
        compute={request.request_id: updated},
        approvals=[record],
        jobs={request.task_id: ticket.job_id},
        pending=None,
        status="running",
    )


async def _edit(
    state: AnalysisState,
    run: NodeRun,
    ctx: ToolContext,
    request: ComputeRequest,
    reply: dict[str, Any],
    kind: str,
    card_value: dict[str, Any],
) -> dict[str, Any]:
    edited = reply["value"].get("spec") or reply["value"].get("request")
    model = REQUEST_MODELS[request.tool]
    try:
        parsed = model.model_validate(edited)
    except ValidationError as exc:
        run.emit(
            "error",
            "the edited request is not valid; the card stays open",
            {"errors": exc.error_count()},
        )
        reopened = dict(card_value)
        reopened["payload"] = {
            **card_value["payload"],
            "note": "The edited request did not validate.",
        }
        return run.update(pending=reopened, status="awaiting_human")
    payload = parsed.model_dump(mode="json")
    ticket: JobTicket = await run.call(
        ctx,
        ENGINE,
        request.tool,
        {_argument(request.tool): payload, "purpose": request.purpose},
    )
    override = request.override or bool(
        _spec_of(request.model_copy(update={"request": payload})).get("parameter_overrides")
    )
    updated = request.model_copy(
        update={
            "request": payload,
            "spec_sha256": request_sha256(request.tool, payload),
            "estimate": ticket.estimate,
            "requires_approval_by": "reviewer"
            if override
            else ticket.estimate.requires_approval_by,
            "override": override,
            "run_ids": ticket.run_ids,
            "status": "pending_approval",
        }
    )
    record = _record(state, run, kind, "edit", reply, request)
    value = await card(run, ctx, updated, note="Edited; approve the edited request to run it.")
    run.emit("interrupt", value["title"], value)
    return run.update(
        compute={request.request_id: updated},
        approvals=[record],
        pending=value,
        status="awaiting_human",
    )


def route_after_approval(state: AnalysisState) -> str:
    if state.get("status") == "insufficient_evidence":
        return "finalise"
    return "await_approval" if state.get("pending") is not None else "approval_gate"


async def job_waiter(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    run = NodeRun(state, runtime, "job_waiter")
    rt = run.runtime
    updates: dict[str, ComputeRequest] = {}
    long_running: list[ComputeRequest] = []
    for request in current_compute(state):
        if request.status != "submitted" or request.job_id is None:
            continue
        ctx = run.tools(task_id=request.task_id)
        try:
            status: JobStatus = await run.call(
                ctx, ENGINE, "wait_job", {"job_id": request.job_id, "timeout_s": rt.poll_seconds}
            )
        except ToolCallFailed as failed:
            # The guard already retried a retryable error; the job cannot be followed.
            updates[request.request_id] = request.model_copy(
                update={"status": "failed", "error": f"{failed.error.code}: {failed.error.message}"}
            )
            continue
        polls = request.polls + 1
        if status.state == "completed":
            updated = request.model_copy(
                update={
                    "status": "completed",
                    "job_state": status.state,
                    "polls": polls,
                    "completed_runs": tuple(
                        ref.model_dump(mode="json") for ref in status.completed_runs
                    ),
                }
            )
        elif status.state in FAILED_JOB_STATES:
            updated = request.model_copy(
                update={
                    "status": "failed",
                    "job_state": status.state,
                    "polls": polls,
                    "error": f"job {status.state}" + (f": {status.error}" if status.error else ""),
                }
            )
        else:
            updated = request.model_copy(update={"job_state": status.state, "polls": polls})
            estimate = request.estimate.estimated_seconds if request.estimate else 0.0
            if estimate > rt.long_job_seconds:
                long_running.append(updated)
        updates[request.request_id] = updated
        run.emit(
            "job",
            f"{request.job_id}: {status.state}",
            {
                "request_id": request.request_id,
                "job_id": request.job_id,
                "state": status.state,
                "stage": status.stage,
                "elapsed_seconds": status.elapsed_seconds,
            },
        )
    if long_running:
        first = long_running[0]
        notice = pending(
            "job_running",
            "A long run is in progress",
            {
                "request_id": first.request_id,
                "job_id": first.job_id,
                "estimate": first.estimate.model_dump(mode="json") if first.estimate else None,
                "message": "The thread resumes when the run completes.",
            },
            ["approve"],
            thread_id=run.thread_id,
            key=f"{first.request_id}:{first.polls}",
        )
        run.emit("interrupt", notice["title"], notice)
        return run.update(compute=updates, pending=notice, status="awaiting_human")
    return run.update(compute=updates, status="running")


def route_wait(state: AnalysisState) -> str:
    if state.get("pending") is not None:
        return "job_notice"
    if any(r.status == "submitted" for r in current_compute(state)):
        return "job_waiter"
    return "join"


def job_notice(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    interrupt(state["pending"])
    del runtime
    return {"pending": None, "status": "running"}
