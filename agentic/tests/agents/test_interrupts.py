"""Human-in-the-loop: clarify then resume, and approve, edit or reject compute (plan 8.5)."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from avk_agents.agents.fixtures.world import AT, DemoWorld, WorldGateway
from avk_agents.schemas.service import PendingInterrupt

from . import support

pytestmark = pytest.mark.integration


def test_clarify_then_resume(tmp_path: Path) -> None:
    """An unclassifiable question raises a clarify card; the chosen reading runs as Q1."""
    chosen: list[str] = []

    def decide(value: Mapping[str, Any]) -> dict[str, Any]:
        if value["kind"] == "clarify_scope":
            keys = [o["key"] for o in value["payload"]["interpretations"]]
            assert "movement_driver" in keys
            chosen.append("movement_driver")
            return {"decision": "choice", "value": "movement_driver", "user": support.REQUESTER}
        return support.approve_everything(value)

    outcome = asyncio.run(
        support.ask(
            support.runtime(tmp_path), "Tell me about the unit-linked reserves", decide=decide
        )
    )
    kinds = [i["kind"] for i in outcome.interrupts]
    assert kinds[0] == "clarify_scope" and chosen == ["movement_driver"]
    assert outcome.state["scope"]["family"] == "movement_driver"
    assert outcome.status == "answered"


def _calls(gateway: WorldGateway, tool: str) -> list[dict[str, Any]]:
    return [c.arguments for c in gateway.recorded if c.tool == tool]


def test_reject_compute_answers_from_existing_runs(tmp_path: Path) -> None:
    gateway = WorldGateway(DemoWorld())

    def decide(value: Mapping[str, Any]) -> dict[str, Any]:
        if value["kind"] == "approve_compute":
            return {"decision": "reject", "note": "not today", "user": support.REVIEWER}
        return support.approve_everything(value)

    outcome = asyncio.run(
        support.ask(support.runtime(tmp_path, gateway), support.Q1, decide=decide)
    )
    assert outcome.status == "answered"
    # Record the rejection with the engine. It issues no token and runs no job.
    assert [a.get("approval_token") for a in _calls(gateway, "submit_aoc")] == [None]
    (decision,) = _calls(gateway, "issue_approval")
    assert decision["decision"] == "reject"
    assert not gateway.world.approvals and not gateway.world.jobs
    assert [(a.interrupt, a.decision) for a in outcome.state["approvals"]] == [
        ("approve_compute", "reject")
    ]
    caveats = outcome.state["draft"].caveats
    assert any("was not approved" in caveat for caveat in caveats)
    assert "**Economic**" not in outcome.state["markdown"]


def test_approve_compute_issues_a_token_then_submits(tmp_path: Path) -> None:
    gateway = WorldGateway(DemoWorld())
    outcome = asyncio.run(support.ask(support.runtime(tmp_path, gateway), support.Q1))
    submits = _calls(gateway, "submit_aoc")
    assert [bool(a.get("approval_token")) for a in submits] == [False, True]
    (issued,) = _calls(gateway, "issue_approval")
    assert issued["decision"] == "approve"
    assert len(gateway.world.jobs) == 1
    (record,) = outcome.state["approvals"]
    assert (record.interrupt, record.decision, record.role) == (
        "approve_compute",
        "approve",
        "reviewer",
    )


def test_edit_compute_resubmits_the_edited_request(tmp_path: Path) -> None:
    """The reviewer keeps two of the four AoC steps; the edited request is estimated, shown
    again, approved and run, and the primary driver comes from the edited chain."""
    gateway = WorldGateway(DemoWorld())
    edits: list[int] = []

    def decide(value: Mapping[str, Any]) -> dict[str, Any]:
        if value["kind"] == "approve_compute" and not edits:
            request = dict(value["payload"]["spec"])
            request["steps"] = request["steps"][:2]
            edits.append(len(request["steps"]))
            return {"decision": "edit", "value": {"request": request}, "user": support.REVIEWER}
        return support.approve_everything(value)

    outcome = asyncio.run(
        support.ask(support.runtime(tmp_path, gateway), support.Q1, decide=decide)
    )
    assert outcome.status == "answered"
    assert [i["kind"] for i in outcome.interrupts] == ["approve_compute", "approve_compute"]
    submits = _calls(gateway, "submit_aoc")
    assert [len(a["request"]["steps"]) for a in submits] == [4, 2, 2]
    assert [bool(a.get("approval_token")) for a in submits] == [False, False, True]
    assert [a.decision for a in outcome.state["approvals"]] == ["edit", "approve"]
    # The edited chain is opening, data roll-forward (+9,000,000) and economic, which ends at
    # the closing run, so the economic step carries 64,423,000 - 9,000,000 = 55,423,000 and
    # is the primary driver.
    assert outcome.state["audit"].verdict == "pass"
    assert (
        "The primary driver is the **Economic** step, at 55,423,000.00."
        in (outcome.state["markdown"])
    )


def test_requester_cannot_approve_reviewer_compute(tmp_path: Path) -> None:
    """The floor-off counterfactual needs a reviewer; a requester's approval is refused and
    the card stays open until a reviewer answers."""
    attempts: list[str] = []

    def decide(value: Mapping[str, Any]) -> dict[str, Any]:
        if value["kind"] == "approve_override" and not attempts:
            attempts.append(value["required_role"])
            return {"decision": "approve", "user": support.REQUESTER}
        return support.approve_everything(value)

    outcome = asyncio.run(support.ask(support.runtime(tmp_path), support.Q3, decide=decide))
    kinds = [i["kind"] for i in outcome.interrupts]
    assert attempts == ["reviewer"]
    assert kinds.count("approve_override") == 2
    assert outcome.status == "answered"


def test_every_interrupt_fits_the_service_contract(tmp_path: Path) -> None:
    """Q3 raises approve_compute, approve_override and job_running; each validates as the
    service's PendingInterrupt (interfaces.md 5.3)."""
    outcome = asyncio.run(support.ask(support.runtime(tmp_path), support.Q3))
    kinds = []
    for value in outcome.interrupts:
        pending = PendingInterrupt.model_validate({**value, "created_at": AT})
        kinds.append(pending.kind)
    assert kinds == ["approve_compute", "approve_override", "job_running"]
