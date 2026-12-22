"""Movement findings and audit facts use the reconciliation breakdown."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from avk_agents.agents.context import NodeRun
from avk_agents.agents.facts import from_result
from avk_agents.agents.fixtures.world import AT, DATA, PRODUCT, DemoWorld, WorldGateway
from avk_agents.agents.gateway import FakeGateway, FixtureCall, ToolCallFailed
from avk_agents.agents.models import ModelFactory
from avk_agents.agents.runtime import AgentRuntime
from avk_agents.agents.specialists.aoc import _templates, movement_attribute, movement_chain
from avk_agents.agents.specialists.base import TaskPacket, Work
from avk_agents.agents.text import placeholder as ph
from avk_agents.config import Settings
from avk_agents.governance.ledger import InMemoryLedger
from avk_agents.schemas.plan import PlanTask
from avk_agents.schemas.tools import AttributionResult

HEADLINE = "ul.total_reserve"


def _work(tmp_path: Path, gateway: FakeGateway | None, opening: str, closing: str) -> Work:
    packet = TaskPacket(
        thread_id="movement",
        question="Why did reserves move between valuations?",
        attempt=1,
        task=PlanTask(
            id="t1",
            agent="aoc",
            objective="Explain the movement",
            inputs={"product": PRODUCT, "headline": HEADLINE},
        ),
        scope={"run_ids": {f"{PRODUCT}:opening": opening, f"{PRODUCT}:closing": closing}},
        user={"user_id": "demo-analyst", "role": "requester"},
        evidence={},
        passages={},
        findings=[],
        compute={},
        previous=None,
        tool_calls=0,
        model_seconds=0.0,
        events_seq=0,
    )
    runtime = AgentRuntime(
        gateway=gateway or WorldGateway(DemoWorld()),
        ledger=InMemoryLedger(),
        models=ModelFactory(provider="offline"),
        settings=Settings.from_env(home=tmp_path / "home"),
        clock=lambda: AT,
    )
    return Work(packet, NodeRun(packet, runtime, "aoc"))


@pytest.mark.parametrize(
    "case, fragment",
    [
        ("listed", "The groups reconcile to the movement"),
        ("unlisted", "in other groups outside the list"),
        ("suppressed", "in groups too small to name"),
        ("small_book", "groups too small to name"),
        ("gap", "is unresolved"),
        ("old", "outside the listed groups"),
    ],
)
def test_movement_sentence_uses_the_available_breakdown(
    tmp_path: Path, case: str, fragment: str
) -> None:
    world = DemoWorld()
    opening = world.official("valuation-opening")
    closing = world.official("valuation-closing")
    calls = []
    for dimension in ("variant_id", "portfolio"):
        args: dict[str, Any] = {
            "run_a": opening,
            "run_b": closing,
            "measure": HEADLINE,
            "dimension": dimension,
            "top_n": 10,
            "min_cell": 10,
        }
        result = world.attribute_movement(**args)
        assert isinstance(result, AttributionResult)
        response = result.model_dump(
            mode="json",
            include={
                "run_a",
                "run_b",
                "measure",
                "dimension",
                "total",
                "seriatim_reconciles",
                "contributions",
                "unexplained",
            },
        )
        small_amount = world.source_item(
            world.runs[closing], HEADLINE, 12.0, label="Suppressed movement"
        )
        other_amount = world.source_item(
            world.runs[closing], HEADLINE, 60.0, label="Other attributable movement"
        )
        if case != "old":
            response["closes"] = case != "gap"
        if case in {"gap", "old"}:
            remainder = world.source_item(
                world.runs[closing], HEADLINE, 1000.0, label="Movement remainder"
            )
            response["unexplained"] = remainder.model_dump(mode="json")
        if case == "unlisted":
            response.update(
                other_attributable=other_amount.model_dump(mode="json"),
                other_groups=1,
                other_policies=10,
            )
        if case in {"suppressed", "small_book"}:
            response.update(
                suppressed=small_amount.model_dump(mode="json"),
                suppressed_policies=12 if case == "suppressed" else None,
            )
        if case == "small_book":
            response["contributions"] = []
        calls.append(FixtureCall(DATA, "attribute_movement", args, [response]))
    work = _work(tmp_path, FakeGateway(calls), opening, closing)
    if case == "small_book":
        with pytest.raises(ToolCallFailed, match="Attribution is unavailable"):
            asyncio.run(movement_attribute(work))
        assert not work.findings and not work.run.runtime.ledger.items("movement")
        assert not work.run.update().get("audit_facts")
        return
    asyncio.run(movement_attribute(work))
    findings = [finding for finding in work.findings if finding.kind == "movement"]
    assert len(findings) == 2
    sentence = findings[-1].statement
    assert fragment in sentence
    assert "largest contribution" in sentence
    if case in {"listed", "unlisted", "suppressed"}:
        assert "reconcile to the movement" in sentence and "unresolved" not in sentence
    if case == "old":
        assert "unresolved" not in sentence and "reconcile to the movement" not in sentence
    if case in {"gap", "old"}:
        assert ph(remainder) in sentence and remainder.evidence_id in findings[-1].evidence_ids
    if case == "gap":
        assert any(f.kind == "caveat" and "tolerance" in f.statement for f in work.findings)
    if case in {"unlisted", "suppressed"}:
        item = other_amount if case == "unlisted" else small_amount
        facts = work.run.update()["audit_facts"]
        assert item.evidence_id in findings[-1].evidence_ids and ph(item) in sentence
        assert facts["cell_sizes"][item.evidence_id] == (10 if case == "unlisted" else 12)


def test_demo_world_reports_omitted_groups_at_the_default_limit() -> None:
    world = DemoWorld()
    a = world.official("valuation-opening")
    b = world.official("valuation-closing")
    short = world.attribute_movement(a, b, HEADLINE, "portfolio")
    full = world.attribute_movement(a, b, HEADLINE, "portfolio", top_n=100)
    assert isinstance(short, AttributionResult) and isinstance(full, AttributionResult)
    assert short.closes and full.closes and short.unexplained.value == full.unexplained.value
    assert short.other_attributable is not None and full.other_attributable is None
    assert short.other_groups == len(full.contributions) - len(short.contributions)
    facts = from_result("attribute_movement", {}, short)
    assert facts["cell_sizes"][short.other_attributable.evidence_id] == short.other_policies


@pytest.mark.parametrize("missing_role", ["opening", "closing"])
def test_scope_requires_templates_for_both_runs(tmp_path: Path, missing_role: str) -> None:
    world = DemoWorld()
    opening = world.official("valuation-opening")
    closing = world.official("valuation-closing")
    work = _work(tmp_path, None, opening, closing)
    assert asyncio.run(_templates(work)) == ("ul-valuation-opening@v", "ul-valuation-closing@v")
    work.scope["run_ids"][f"{PRODUCT}:{missing_role}"] = world.official("capital-closing")
    assert asyncio.run(_templates(work)) is None
    asyncio.run(movement_chain(work))
    assert not work.requests
    assert any("No registered opening and closing templates" in f.statement for f in work.findings)
