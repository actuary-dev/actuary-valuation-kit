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
from avk_agents.agents.interrupts import is_hitl, pending_from, resume_for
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
    fields: dict[str, Any] = {
        "gateway": gateway or WorldGateway(DemoWorld()),
        "ledger": InMemoryLedger(),
        "models": ModelFactory(provider="offline"),
        "settings": settings,
        "events": sink,
        "clock": lambda: AT,
    }
    return AgentRuntime(**{**fields, **overrides})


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
        raw = interrupts[0].value
        value = pending_from(raw, thread_id=thread_id, interrupt_id=interrupts[0].id)
        seen.append(value)
        reply = decide(value)
        if is_hitl(raw):  # a specialist's human-in-the-loop middleware asks
            reply = resume_for(raw, reply["decision"], choice=reply.get("value"))
        result = await graph.ainvoke(
            Command(resume={interrupts[0].id: reply} if len(interrupts) > 1 else reply),
            config,
            context=rt,
        )
    return Outcome(dict(result), seen)


# Walkthrough fixtures (agents/fixtures/*.json) -------------------------------------------------

WALKTHROUGHS: dict[str, tuple[str, str]] = {
    "q1_movement": (Q1, "Q1 (plan 9.1): unit-linked reserve movement with a chained AoC"),
    "q2_cross_basis": (Q2, "Q2 (plan 9.2): IFRS 17 against Solvency II for unit-linked"),
    "q3_asymmetry": (
        Q3,
        "Q3 (plan 9.3): interest-rate asymmetry with a ladder and a floor-off run",
    ),
}


async def record(name: str, home: Path) -> tuple[dict[str, Any], Outcome]:
    """Run a walkthrough on the demo world and return its fixture document and outcome."""
    from avk_agents.agents.fixtures.world import fixture_document

    question, description = WALKTHROUGHS[name]
    gateway = WorldGateway(DemoWorld())
    outcome = await ask(runtime(home, gateway), question)
    return fixture_document(name, description, gateway.recorded), outcome


def main() -> None:
    """Re-record the committed fixtures: `uv run python -m tests.agents.support`."""
    import asyncio
    import tempfile

    from avk_agents.agents.fixtures.world import write_fixture
    from avk_agents.agents.gateway import fixture_path

    for name in WALKTHROUGHS:
        document, outcome = asyncio.run(record(name, Path(tempfile.mkdtemp())))
        assert outcome.status == "answered", (name, outcome.state.get("reason"))
        write_fixture(fixture_path(name), document)
        print(f"{name}: {len(document['calls'])} calls")


if __name__ == "__main__":
    main()
