"""Per-node plumbing: the runtime from LangGraph's context, budgets, events and tool contexts.

Every node starts with `NodeRun(state, runtime, node)`. It seeds the shared budget and event
counters from the checkpointed state (so a restarted process continues from the stored totals),
hands out `ToolContext`s for guarded calls, and returns the counter updates the node adds to the
state (`tool_calls`, `model_seconds`, `events_seq`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from langgraph.runtime import Runtime

from avk_agents.agents.facts import merge_facts
from avk_agents.agents.gateway import ToolContext, ToolResultGuard
from avk_agents.agents.runtime import AgentRuntime


def agent_runtime(runtime: Runtime[AgentRuntime] | AgentRuntime) -> AgentRuntime:
    if isinstance(runtime, AgentRuntime):
        return runtime
    context = runtime.context
    if not isinstance(context, AgentRuntime):
        raise RuntimeError("the graph needs an AgentRuntime as its context")
    return context


class NodeRun:
    def __init__(
        self,
        state: Mapping[str, Any],
        runtime: Runtime[AgentRuntime] | AgentRuntime,
        node: str,
    ) -> None:
        self.runtime = agent_runtime(runtime)
        self.node = node
        self.thread_id = str(state["thread_id"])
        self.runtime.budget.seed(
            self.thread_id,
            int(state.get("tool_calls", 0) or 0),
            float(state.get("model_seconds", 0.0) or 0.0),
        )
        self.runtime.log.seed(self.thread_id, int(state.get("events_seq", 0) or 0))
        self.guard = ToolResultGuard(self.runtime)
        self._contexts: list[ToolContext] = []
        self.model_seconds = 0.0

    def tools(self, task_id: str | None = None) -> ToolContext:
        ctx = ToolContext(thread_id=self.thread_id, node=self.node, task_id=task_id)
        self._contexts.append(ctx)
        return ctx

    async def call(
        self,
        ctx: ToolContext,
        server: str,
        tool: str,
        arguments: Mapping[str, Any],
        *,
        counted: bool = True,
    ) -> Any:
        return await self.guard.call(ctx, server, tool, arguments, counted=counted)

    def emit(self, kind: str, message: str, payload: Mapping[str, Any] | None = None) -> None:
        self.runtime.log.emit(self.thread_id, kind, message, node=self.node, payload=payload)

    def add_model_seconds(self, seconds: float) -> None:
        self.model_seconds += seconds

    def counters(self) -> dict[str, Any]:
        return {
            "tool_calls": sum(ctx.calls for ctx in self._contexts),
            "model_seconds": self.model_seconds,
            "events_seq": self.runtime.log.seq(self.thread_id),
        }

    def update(self, **values: Any) -> dict[str, Any]:
        """A node's state update with the counters, audit facts and evidence origins."""
        facts: dict[str, Any] = {}
        origins: dict[str, dict[str, Any]] = {}
        for ctx in self._contexts:
            facts = merge_facts(facts, ctx.facts)
            for key, origin in ctx.origins.items():
                origins.setdefault(key, origin)
        facts = merge_facts(facts, values.pop("audit_facts", {}))
        extra: dict[str, Any] = {}
        if facts:
            extra["audit_facts"] = facts
        if origins:
            extra["evidence_origins"] = origins
        return {**values, **extra, **self.counters()}
