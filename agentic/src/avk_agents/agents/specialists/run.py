"""The specialist node: runs one plan task, offline recipe or language-model agent (8.3, 8.4).

Registered once per agent name (`aoc`, `cross_basis`, `sensitivity`, `data_analyst`,
`methodology`) so the graph's topology matches plan section 8.1; the dispatcher reaches them
with `Send`. Tool errors that exhaust their retries, and budget exhaustion, fail the task (the
graph decides what that means for the question); anything else propagates, so a crash is a
crash and the checkpoint resumes the node.
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from avk_agents.agents.context import NodeRun
from avk_agents.agents.gateway import ToolCallFailed
from avk_agents.agents.runtime import AgentRuntime, BudgetExhausted
from avk_agents.agents.specialists import aoc, cross_basis, data_analyst, methodology, sensitivity
from avk_agents.agents.specialists.base import Recipe, TaskPacket, Work

RECIPES: dict[str, Recipe] = {
    "movement.size": aoc.movement_size,
    "movement.attribute": aoc.movement_attribute,
    "movement.chain": aoc.movement_chain,
    "capital.movement": aoc.capital_movement,
    "ifrs.csm_movement": cross_basis.ifrs_csm_movement,
    "crossbasis.ifrs": cross_basis.crossbasis_ifrs,
    "crossbasis.sii": cross_basis.crossbasis_sii,
    "crossbasis.mechanisms": cross_basis.crossbasis_mechanisms,
    "crossbasis.settings": data_analyst.crossbasis_settings,
    "asym.analytics": data_analyst.asym_analytics,
    "asym.existing": sensitivity.asym_existing,
    "asym.ladder": sensitivity.asym_ladder,
    "asym.counterfactual": sensitivity.asym_counterfactual,
    "lineage.reserves": methodology.lineage_reserves,
    "lineage.ifrs": methodology.lineage_ifrs,
    "lineage.capital": methodology.lineage_capital,
    "lineage.asymmetry": methodology.lineage_asymmetry,
    "crossbasis.citations": methodology.crossbasis_citations,
}


async def specialist(packet: TaskPacket, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    task = packet["task"]
    run = NodeRun(packet, runtime, node=task.agent)
    work = Work(packet, run)
    phase = "analyse" if work.my_compute() else "start"
    run.emit(
        "node_started",
        f"{task.agent} {task.id}: {task.objective}",
        {"task_id": task.id, "agent": task.agent, "phase": phase},
    )
    recipe = RECIPES.get(task.inputs.get("recipe", ""))
    try:
        if run.runtime.models.uses_llm(task.agent):
            from avk_agents.agents.specialists.llm import run_llm

            await run_llm(work)
        elif recipe is not None:
            await recipe(work)
        else:
            work.fail(f"no offline recipe for task {task.id}")
    except BudgetExhausted as exhausted:
        work.fail(f"budget: {exhausted.what}")
    except ToolCallFailed as failed:
        work.fail(f"{failed.error.code}: {failed.error.message}")
    for finding in work.findings:
        run.emit(
            "finding",
            finding.finding_id,
            {"task_id": task.id, "finding": finding.model_dump(mode="json")},
        )
    run.emit(
        "node_finished",
        f"{task.agent} {task.id}: {work.status}",
        {"task_id": task.id, "status": work.status, "error": work.error},
    )
    return work.update()
