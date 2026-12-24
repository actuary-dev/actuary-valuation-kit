"""The deterministic plan validator (plan 8.2) and its rejection loop in the graph."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway
from avk_agents.agents.models import ModelFactory
from avk_agents.agents.nodes.planning import CALLS_PER_TASK, MAX_COMPUTE_TASKS, validate
from avk_agents.agents.runtime import AgentRuntime
from avk_agents.schemas.plan import Plan, PlanTask

from . import support
from .test_models import ScriptedChatModel, text


@pytest.fixture(scope="module")
def rt(tmp_path_factory: pytest.TempPathFactory) -> AgentRuntime:
    return support.runtime(tmp_path_factory.mktemp("planning"))


def task(task_id: str, agent: str = "aoc", **fields: Any) -> PlanTask:
    fields.setdefault("inputs", {"product": "UNIT_LINKED"})
    return PlanTask.model_validate({"id": task_id, "agent": agent, "objective": "x", **fields})


def check(
    rt: AgentRuntime, *tasks: PlanTask, role: str = "requester", calls_left: int = 40
) -> list[str]:
    plan = Plan.model_construct(interpretation="x", tasks=tasks, stop_conditions=())
    return validate(
        plan,
        semantic=rt.semantic,
        capabilities=rt.capabilities,
        products=["UNIT_LINKED"],
        role=role,
        calls_left=calls_left,
    )


def test_a_well_formed_plan_passes(rt: AgentRuntime) -> None:
    plan = (
        task("t1", expected_evidence=("ul.total_reserve",)),
        task("t2", compute="standard", depends_on=("t1",)),
        task("t3", "methodology", depends_on=("t1", "t2")),
    )
    assert check(rt, *plan) == []


@pytest.mark.parametrize(
    ("tasks", "error"),
    [
        ((task("t1"), task("t1")), "task ids are not unique"),
        ((task("t1", depends_on=("t9",)),), "t1: depends on unknown tasks t9"),
        ((task("t1", depends_on=("t1",)),), "t1: depends on itself"),
        (
            (task("t1", depends_on=("t2",)), task("t2", depends_on=("t1",))),
            "the task dependencies contain a cycle",
        ),
        (
            (task("t1", inputs={"product": "ANNUITY_X"}),),
            "t1: unknown product ANNUITY_X",
        ),
        (
            (task("t1", expected_evidence=("ul.no_such_measure",)),),
            "t1: unknown semantic measure ul.no_such_measure",
        ),
        # The unit-linked reserve is not a term-assurance measure.
        (
            (task("t1", inputs={"product": "TERM"}, expected_evidence=("ul.total_reserve",)),),
            "t1: measure ul.total_reserve does not apply to TERM",
        ),
        ((task("t1", "methodology", compute="light"),), "t1: the methodology agent cannot"),
        # Term assurance has no equity shock in the capability matrix.
        (
            (
                task(
                    "t1",
                    "sensitivity",
                    compute="standard",
                    inputs={"product": "TERM", "shock": "equity"},
                ),
            ),
            "t1: TERM does not support equity shocks",
        ),
        (
            tuple(task(f"t{n}", compute="light") for n in range(1, MAX_COMPUTE_TASKS + 2)),
            "the plan requests compute in more than",
        ),
    ],
)
def test_invalid_plans_are_rejected(
    rt: AgentRuntime, tasks: tuple[PlanTask, ...], error: str
) -> None:
    errors = check(rt, *tasks, calls_left=400)
    assert any(e.startswith(error) for e in errors), errors


def test_unknown_agents_are_rejected(rt: AgentRuntime) -> None:
    # The schema refuses the name, so build the task unvalidated, as a buggy planner might.
    fields: dict[str, Any] = {"agent": "trader"}
    rogue = PlanTask.model_construct(
        id="t1", objective="x", inputs={}, depends_on=(), compute="none", **fields
    )
    assert "t1: unknown agent trader" in check(rt, rogue)


def test_a_viewer_may_not_request_compute(rt: AgentRuntime) -> None:
    computing = task("t1", compute="standard")
    assert check(rt, computing, role="viewer") == ["t1: a viewer may not request compute"]
    assert check(rt, task("t1"), role="viewer") == []


def test_the_plan_must_fit_the_remaining_budget(rt: AgentRuntime) -> None:
    # Three tasks, one computing: 3 x 2 calls + 2 for the submission (with and without a token)
    # = 8 calls at least.
    plan = (task("t1"), task("t2", compute="light"), task("t3", "methodology"))
    assert CALLS_PER_TASK == 2
    assert check(rt, *plan, calls_left=8) == []
    assert check(rt, *plan, calls_left=7) == [
        "the plan does not fit the remaining tool-call budget"
    ]


def test_a_planner_that_keeps_failing_validation_ends_the_question(tmp_path: Path) -> None:
    """The planner model proposes a plan with an unknown measure twice; after the second
    rejection (MAX_REJECTIONS) the thread ends with the validator's reasons."""
    bad = {
        "interpretation": "x",
        "tasks": [
            {
                "id": "t1",
                "agent": "aoc",
                "objective": "Size the movement",
                "inputs": {"product": "UNIT_LINKED"},
                "expected_evidence": ["ul.made_up"],
            }
        ],
    }
    strong = ScriptedChatModel(script=[text(json.dumps(bad)), text(json.dumps(bad))])
    gateway = WorldGateway(DemoWorld())
    rt = support.runtime(
        tmp_path, gateway, models=ModelFactory(provider="offline", chat_models={"strong": strong})
    )
    outcome = asyncio.run(support.ask(rt, support.Q1))
    assert outcome.status == "insufficient_evidence"
    assert outcome.state["reason"] == (
        "the plan failed validation: t1: unknown semantic measure ul.made_up"
    )
    # The second request carried the first rejection back to the planner.
    second = "\n".join(str(m.content) for m in strong.seen[1])
    assert "unknown semantic measure ul.made_up" in second
    # Only scope resolution ran tools (the run listing, the standing of the runs and the
    # templates' official runs); no specialist started.
    assert [c.tool for c in gateway.recorded] == [
        "list_runs",
        "get_run_standing",
        "list_templates",
    ]
