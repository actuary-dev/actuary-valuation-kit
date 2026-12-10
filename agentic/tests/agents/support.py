"""Offline graph harness: the invented demo world, the real WP5 governance and a driver."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langgraph.types import Command

from avk_agents.agents.checkpoint import memory_checkpointer
from avk_agents.agents.fixtures.world import AT, DemoWorld, WorldGateway
from avk_agents.agents.gateway import ToolGateway
from avk_agents.agents.graph import build_graph
from avk_agents.agents.models import ModelFactory
from avk_agents.agents.runtime import AgentRuntime
from avk_agents.agents.state import initial_state
from avk_agents.config import Settings
from avk_agents.governance.ledger import InMemoryLedger

REQUESTER = {"user_id": "demo-analyst", "role": "requester"}
REVIEWER = {"user_id": "demo-reviewer", "role": "reviewer"}

Q1 = "Why did the unit-linked reserves increase between the last two valuations?"
Q2 = (
    "Why did unit-linked SCR rise while IFRS 17 CSM fell, and how do the technical "
    "provisions compare?"
)
Q3 = "Why is the unit-linked interest-rate sensitivity asymmetric?"


def runtime(
    tmp_path: Path,
    gateway: ToolGateway | None = None,
    *,
    events: list[dict[str, Any]] | None = None,
    **overrides: Any,
) -> AgentRuntime:
    sink = events.append if events is not None else (lambda event: None)
    settings = Settings.from_env(home=tmp_path / "home")
    return AgentRuntime(
        gateway=gateway or WorldGateway(DemoWorld()),
        ledger=InMemoryLedger(),
        models=ModelFactory(provider="offline"),
        settings=settings,
        events=sink,
        clock=lambda: AT,
        **overrides,
    )


Decide = Callable[[dict[str, Any]], dict[str, Any]]


def approve_everything(value: Mapping[str, Any]) -> dict[str, Any]:
    """Approve compute, release answers and take the default reading of a clarify card."""
    kind = value.get("kind")
    allowed = list(value.get("allowed_decisions", []))
    if kind == "clarify_scope":
        options = value.get("payload", {}).get("interpretations", [])
        default = next((o for o in options if o.get("default")), options[0] if options else {})
        return {"decision": "choice", "value": default.get("key", ""), "user": REQUESTER}
    if kind == "release_answer":
        return {"decision": "release", "user": REVIEWER}
    decision = "approve" if "approve" in allowed else (allowed[0] if allowed else "approve")
    return {"decision": decision, "user": REVIEWER}


@dataclass
class Outcome:
    state: dict[str, Any]
    interrupts: list[dict[str, Any]] = field(default_factory=list)

    @property
    def status(self) -> str:
        return str(self.state.get("status"))


async def ask(
    rt: AgentRuntime,
    question: str,
    *,
    thread_id: str = "thread-1",
    decide: Decide = approve_everything,
    tags: tuple[str, ...] = (),
    graph: Any = None,
    max_resumes: int = 12,
) -> Outcome:
    """Run a thread to its end, answering each interrupt with `decide`."""
    graph = graph or build_graph(memory_checkpointer())
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 200}
    result = await graph.ainvoke(
        initial_state(question, thread_id=thread_id, user=REQUESTER, tags=tags),
        config,
        context=rt,
    )
    seen: list[dict[str, Any]] = []
    for _ in range(max_resumes):
        interrupts = result.get("__interrupt__") or []
        if not interrupts:
            break
        value = dict(interrupts[0].value)
        seen.append(value)
        reply = decide(value)
        result = await graph.ainvoke(
            Command(resume={interrupts[0].id: reply} if len(interrupts) > 1 else reply),
            config,
            context=rt,
        )
    return Outcome(dict(result), seen)
