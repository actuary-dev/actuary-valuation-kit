"""The Chief Actuary planner and the deterministic plan validator (plan sections 8.2, 8.3).

The planner returns a structured `Plan`: the template plan offline, or the strong tier's plan
(falling back to the template if the model's reply does not validate). `validate_plan` checks the
plan before anything runs: unique ids and known agents, an acyclic dependency graph, compute that
the capability matrix and the user's role allow, a plan that fits the remaining call budget, and
expected evidence that names known semantic measures for the task's product. An invalid plan
goes back to the planner with the errors; a second rejection ends the thread as
`insufficient_evidence`.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from langgraph.runtime import Runtime

from avk_agents.agents.context import NodeRun
from avk_agents.agents.gateway import ToolCallFailed
from avk_agents.agents.models import StructuredOutputError, system_and_user
from avk_agents.agents.offline.planner import PlanningGap, plan_question, reserve_measures
from avk_agents.agents.prompts import system_prompt
from avk_agents.agents.runtime import AgentRuntime, BudgetExhausted
from avk_agents.agents.state import AnalysisState
from avk_agents.agents.tools import DATA
from avk_agents.schemas.engine import CapabilityMatrix
from avk_agents.schemas.plan import Plan
from avk_agents.semantic.registry import SemanticLayer

AGENTS = ("aoc", "cross_basis", "sensitivity", "data_analyst", "methodology")
COMPUTE_AGENTS = ("aoc", "sensitivity")
MAX_COMPUTE_TASKS = 4
MAX_REJECTIONS = 2
CALLS_PER_TASK = 2  # the least a task costs; compute tasks add their submissions


async def planner(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    run = NodeRun(state, runtime, "planner")
    rt = run.runtime
    scope = state.get("scope", {})
    feedback = list(state.get("plan_feedback", []))
    template = plan_question(scope, rt.semantic, rt.capabilities, feedback=feedback)
    plan: Plan | PlanningGap = template
    if rt.models.uses_llm("planner") and not isinstance(template, PlanningGap):
        products = list(scope.get("products", []))
        prompt = system_prompt(
            "planner",
            semantic=rt.semantic,
            capabilities=rt.capabilities,
            products=products,
            response_model=Plan,
            overrides=rt.settings.prompt_text,
        )
        messages = system_and_user(
            prompt.text,
            json.dumps(
                {"question": state["question"], "scope": dict(scope), "failed_checks": feedback},
                default=str,
            ),
        )
        try:
            plan, seconds = await rt.models.structured(
                "planner", Plan, messages, budget=rt.budget, thread_id=run.thread_id
            )
            run.add_model_seconds(seconds)
        except (StructuredOutputError, BudgetExhausted) as exc:
            run.emit("error", f"the planner fell back to its template: {type(exc).__name__}")
            plan = template
    if isinstance(plan, PlanningGap):
        run.emit("status", "no plan", {"reason": plan.reason})
        return run.update(status="insufficient_evidence", reason=plan.reason)
    run.emit(
        "plan",
        f"plan for attempt {state.get('attempts', 1)}",
        {"plan": plan.model_dump(mode="json"), "attempt": state.get("attempts", 1)},
    )
    return run.update(plan=plan)


def route_planner(state: AnalysisState) -> str:
    return "finalise" if state.get("status") == "insufficient_evidence" else "validate_plan"


def _cycle(plan: Plan) -> bool:
    graph = {task.id: set(task.depends_on) for task in plan.tasks}
    done: set[str] = set()
    while True:
        ready = [task for task, deps in graph.items() if task not in done and deps <= done]
        if not ready:
            return len(done) < len(graph)
        done.update(ready)


def validate(
    plan: Plan,
    *,
    semantic: SemanticLayer,
    capabilities: CapabilityMatrix,
    products: Sequence[str],
    role: str,
    calls_left: int,
    max_compute_tasks: int = MAX_COMPUTE_TASKS,
) -> list[str]:
    """Deterministic plan checks (plan 8.2). An empty list means the plan may run."""
    errors: list[str] = []
    ids = [task.id for task in plan.tasks]
    if len(set(ids)) != len(ids):
        errors.append("task ids are not unique")
    known = set(ids)
    for task in plan.tasks:
        if task.agent not in AGENTS:
            errors.append(f"{task.id}: unknown agent {task.agent}")
        missing = [dep for dep in task.depends_on if dep not in known]
        if missing:
            errors.append(f"{task.id}: depends on unknown tasks {', '.join(missing)}")
        if task.id in task.depends_on:
            errors.append(f"{task.id}: depends on itself")
        product = task.inputs.get("product") or (products[0] if products else "")
        if product and product not in capabilities.products:
            errors.append(f"{task.id}: unknown product {product}")
            continue
        for key in task.expected_evidence:
            measure = semantic.measures.get(key)
            if measure is None:
                errors.append(f"{task.id}: unknown semantic measure {key}")
            elif product and not measure.applies_to(product):
                errors.append(f"{task.id}: measure {key} does not apply to {product}")
        if task.compute != "none":
            if task.agent not in COMPUTE_AGENTS:
                errors.append(f"{task.id}: the {task.agent} agent cannot request compute")
            if role == "viewer":
                errors.append(f"{task.id}: a viewer may not request compute")
            if product:
                caps = capabilities.product(product)
                if "Valuation" not in caps.run_types and "Sensitivities" not in caps.run_types:
                    errors.append(f"{task.id}: {product} has no run type to compute with")
                shock = task.inputs.get("shock")
                if shock and shock not in caps.supported_shocks:
                    errors.append(f"{task.id}: {product} does not support {shock} shocks")
    if not errors and _cycle(plan):
        errors.append("the task dependencies contain a cycle")
    compute = [task for task in plan.tasks if task.compute != "none"]
    if len(compute) > max_compute_tasks:
        errors.append(f"the plan requests compute in more than {max_compute_tasks} tasks")
    needed = CALLS_PER_TASK * len(plan.tasks) + 2 * len(compute)
    if needed > calls_left:
        errors.append("the plan does not fit the remaining tool-call budget")
    return errors


async def validate_plan(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    run = NodeRun(state, runtime, "validate_plan")
    rt = run.runtime
    plan = state.get("plan")
    if plan is None:
        return run.update(status="insufficient_evidence", reason="no plan to validate")
    errors = validate(
        plan,
        semantic=rt.semantic,
        capabilities=rt.capabilities,
        products=state.get("scope", {}).get("products", []),
        role=str(state.get("user", {}).get("role", "requester")),
        calls_left=rt.budget.calls_left(run.thread_id),
        max_compute_tasks=rt.settings.graph_int("max_compute_tasks", MAX_COMPUTE_TASKS),
    )
    if not errors:
        # Check disclosure before a headline comparison can enter the ledger.
        scope = state.get("scope", {})
        basis = scope.get("measure_family", "reserving")
        if scope.get("family") == "movement_driver" and basis in {"reserving", "be", "bel", "mc"}:
            ctx = run.tools()
            for product in scope["products"]:
                opening_id = scope["run_ids"].get(f"{product}:opening_valuation")
                closing_id = scope["run_ids"].get(f"{product}:closing_valuation")
                measures = reserve_measures(run.runtime.semantic, product, basis)
                if not opening_id or not closing_id or not measures:
                    continue
                try:
                    await run.call(
                        ctx,
                        DATA,
                        "attribute_movement",
                        dict(
                            run_a=opening_id,
                            run_b=closing_id,
                            measure=measures.headline,
                            dimension="variant_id",
                            top_n=10,
                            min_cell=10,
                        ),
                    )
                except BudgetExhausted:
                    return run.update(
                        status="insufficient_evidence", reason="Attribution is unavailable"
                    )
                except ToolCallFailed as failed:
                    if failed.error.code == "guardrail":
                        return run.update(
                            status="insufficient_evidence", reason="Attribution is unavailable"
                        )
        run.emit("plan", "plan validated", {"tasks": [task.id for task in plan.tasks]})
        return run.update(plan_rejections=0)
    rejections = state.get("plan_rejections", 0) + 1
    run.emit("error", "plan rejected", {"errors": errors, "rejections": rejections})
    if rejections >= rt.settings.graph_int("max_rejections", MAX_REJECTIONS):
        return run.update(
            plan=None,
            plan_rejections=rejections,
            status="insufficient_evidence",
            reason="the plan failed validation: " + "; ".join(errors),
        )
    return run.update(
        plan=None,
        plan_rejections=rejections,
        plan_feedback=[*state.get("plan_feedback", []), *errors],
    )


def route_validate(state: AnalysisState) -> str:
    if state.get("status") == "insufficient_evidence":
        return "finalise"
    return "dispatch" if state.get("plan") is not None else "planner"
