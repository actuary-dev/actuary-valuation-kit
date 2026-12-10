"""The dispatcher (a `Send` fan-out of ready tasks) and the join (plan sections 8.1 and 8.4).

A task is ready when it has no result yet and every task it depends on has finished (done,
failed or skipped), or when it is waiting for compute and all its requests have ended
(completed, failed or rejected): it then runs again to analyse the runs. Parallel results merge
through the state's reducers. The join decides what happens next: the approval gate, the job
waiter, another dispatch, or the synthesiser; an exhausted budget ends the question.
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import Send

from avk_agents.agents.context import NodeRun
from avk_agents.agents.runtime import AgentRuntime
from avk_agents.agents.specialists.base import TERMINAL_COMPUTE, TaskPacket
from avk_agents.agents.state import (
    AnalysisState,
    ComputeRequest,
    current_findings,
    current_results,
)
from avk_agents.schemas.plan import PlanTask

FINISHED = ("done", "failed", "skipped")


def current_compute(state: AnalysisState) -> list[ComputeRequest]:
    prefix = f"{state.get('attempts', 1)}:"
    return [r for key, r in sorted(state.get("compute", {}).items()) if key.startswith(prefix)]


def ready_tasks(state: AnalysisState) -> list[PlanTask]:
    plan = state.get("plan")
    if plan is None:
        return []
    results = current_results(state)
    compute = current_compute(state)
    ready: list[PlanTask] = []
    for task in plan.tasks:
        result = results.get(task.id)
        if result is None:
            if all(
                results.get(dep) is not None and results[dep].status in FINISHED
                for dep in task.depends_on
            ):
                ready.append(task)
        elif result.status == "awaiting_job":
            mine = [r for r in compute if r.task_id == task.id]
            if mine and all(r.status in TERMINAL_COMPUTE for r in mine):
                ready.append(task)
    return ready


def packet(state: AnalysisState, task: PlanTask) -> TaskPacket:
    return TaskPacket(
        thread_id=state["thread_id"],
        question=state["question"],
        attempt=state.get("attempts", 1),
        task=task,
        scope=state.get("scope", {}),
        user=state.get("user", {}),
        evidence=state.get("evidence", {}),
        passages=state.get("passages", {}),
        findings=current_findings(state),
        compute=state.get("compute", {}),
        previous=current_results(state).get(task.id),
        tool_calls=state.get("tool_calls", 0),
        model_seconds=state.get("model_seconds", 0.0),
        events_seq=state.get("events_seq", 0),
    )


def dispatch(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    run = NodeRun(state, runtime, "dispatch")
    tasks = ready_tasks(state)
    if tasks:
        run.emit(
            "status",
            "dispatching " + ", ".join(task.id for task in tasks),
            {"tasks": [task.id for task in tasks], "parallel": len(tasks)},
        )
    return run.update(status="running")


def route_tasks(state: AnalysisState) -> list[Send] | str:
    tasks = ready_tasks(state)
    if not tasks:
        return "join"
    return [Send(task.agent, packet(state, task)) for task in tasks]


def join(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    run = NodeRun(state, runtime, "join")
    results = current_results(state)
    budget = [r for r in results.values() if (r.error or "").startswith("budget")]
    if budget:
        what = (budget[0].error or "budget").split(":", 1)[-1].strip()
        run.emit("status", "budget exhausted", {"budget": what})
        return run.update(
            status="insufficient_evidence",
            reason=f"the question used its {what} budget before the evidence was complete",
        )
    return run.update()


def route_join(state: AnalysisState) -> str:
    if state.get("status") == "insufficient_evidence":
        return "finalise"
    compute = current_compute(state)
    if any(r.status == "pending_approval" for r in compute):
        return "approval_gate"
    if any(r.status == "submitted" for r in compute):
        return "job_waiter"
    if ready_tasks(state):
        return "dispatch"
    return "synthesiser"
