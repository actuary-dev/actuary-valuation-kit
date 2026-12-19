"""The LangGraph topology (plan section 8.1); `build_graph` is the entry point.

```
START -> intake -(ambiguous)-> clarify -> intake
intake -> scope_resolver -> planner -> validate_plan -(invalid)-> planner
validate_plan -> dispatch -(Send)-> aoc | cross_basis | sensitivity | data_analyst | methodology
specialists -> join -> approval_gate -> await_approval -> approval_gate ...
                    -> job_waiter (loops; long jobs -> job_notice) -> join
                    -> dispatch (tasks pending)
                    -> synthesiser -> audit_gate -(fail, attempt <= 2)-> planner
                                                 -(qualified or external)-> release -> renderer
                                                 -(pass)-> renderer -> END
any refusal or exhausted budget -> finalise -> END
```

The graph receives its `AgentRuntime` (gateway, ledger, models, events, verifier, settings) as
LangGraph's runtime context (`context_schema`), so nothing here imports a server, the catalogue
or storage. Budgets per question: 40 tool calls and 10 minutes of model time
(`runtime.Budget`).
"""

from __future__ import annotations

from typing import Any, cast

from langgraph.graph import END, START, StateGraph
from langgraph.types import Checkpointer

from avk_agents.agents.nodes.answer import (
    audit_gate,
    finalise,
    release,
    renderer,
    route_audit,
    route_release,
    route_renderer,
    route_synthesiser,
    synthesiser,
)
from avk_agents.agents.nodes.compute import (
    approval_gate,
    await_approval,
    job_notice,
    job_waiter,
    route_after_approval,
    route_gate,
    route_wait,
)
from avk_agents.agents.nodes.dispatch import dispatch, join, route_join, route_tasks
from avk_agents.agents.nodes.intake import clarify, intake, route_intake
from avk_agents.agents.nodes.planning import (
    AGENTS,
    planner,
    route_planner,
    route_validate,
    validate_plan,
)
from avk_agents.agents.nodes.scope import clarify_runs, route_scope, scope_resolver
from avk_agents.agents.runtime import AgentRuntime
from avk_agents.agents.specialists.base import TaskPacket
from avk_agents.agents.specialists.run import specialist
from avk_agents.agents.state import AnalysisState


def build_graph(checkpointer: Checkpointer = None) -> Any:
    """The compiled graph. Pass a checkpointer for interrupts and crash recovery."""
    graph: StateGraph[AnalysisState, AgentRuntime, AnalysisState, AnalysisState] = StateGraph(
        AnalysisState, context_schema=AgentRuntime
    )
    graph.add_node("intake", intake)
    graph.add_node("clarify", clarify)
    graph.add_node("scope_resolver", scope_resolver)
    graph.add_node("clarify_runs", clarify_runs)
    graph.add_node("planner", planner)
    graph.add_node("validate_plan", validate_plan)
    graph.add_node("dispatch", dispatch)
    for agent in AGENTS:
        # The specialist reads a TaskPacket (the Send payload), not the graph state.
        graph.add_node(agent, cast(Any, specialist), input_schema=TaskPacket)
    graph.add_node("join", join)
    graph.add_node("approval_gate", approval_gate)
    graph.add_node("await_approval", await_approval)
    graph.add_node("job_waiter", job_waiter)
    graph.add_node("job_notice", job_notice)
    graph.add_node("synthesiser", synthesiser)
    graph.add_node("audit_gate", audit_gate)
    graph.add_node("release", release)
    graph.add_node("renderer", renderer)
    graph.add_node("finalise", finalise)

    graph.add_edge(START, "intake")
    graph.add_conditional_edges("intake", route_intake, ["clarify", "scope_resolver", "finalise"])
    graph.add_edge("clarify", "intake")
    graph.add_conditional_edges(
        "scope_resolver", route_scope, ["planner", "finalise", "clarify_runs"]
    )
    graph.add_edge("clarify_runs", "scope_resolver")
    graph.add_conditional_edges("planner", route_planner, ["validate_plan", "finalise"])
    graph.add_conditional_edges(
        "validate_plan", route_validate, ["planner", "dispatch", "finalise"]
    )
    graph.add_conditional_edges("dispatch", route_tasks, [*AGENTS, "join"])
    for agent in AGENTS:
        graph.add_edge(agent, "join")
    graph.add_conditional_edges(
        "join",
        route_join,
        ["approval_gate", "job_waiter", "dispatch", "synthesiser", "finalise"],
    )
    graph.add_conditional_edges("approval_gate", route_gate, ["await_approval", "join", "finalise"])
    graph.add_conditional_edges(
        "await_approval", route_after_approval, ["await_approval", "approval_gate", "finalise"]
    )
    graph.add_conditional_edges("job_waiter", route_wait, ["job_notice", "job_waiter", "join"])
    graph.add_edge("job_notice", "job_waiter")
    graph.add_conditional_edges("synthesiser", route_synthesiser, ["audit_gate", "finalise"])
    graph.add_conditional_edges(
        "audit_gate", route_audit, ["release", "renderer", "planner", "finalise"]
    )
    graph.add_conditional_edges(
        "release", route_release, ["release", "renderer", "planner", "finalise"]
    )
    graph.add_conditional_edges("renderer", route_renderer, ["finalise", END])
    graph.add_edge("finalise", END)
    return graph.compile(checkpointer=checkpointer, name="avk-agents")
