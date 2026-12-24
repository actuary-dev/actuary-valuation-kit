"""The released answer carries its chained AoC bridge for the frontend (interfaces.md 7,
`extra.aoc_waterfall`): stored ledger items only, in chain order, telescoping."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from avk_agents.agents.nodes.answer import aoc_waterfall
from avk_agents.schemas.data import Waterfall

from . import support

pytestmark = pytest.mark.integration


def test_q1_answer_carries_a_telescoping_aoc_waterfall(tmp_path: Path) -> None:
    rt = support.runtime(tmp_path)
    outcome = asyncio.run(support.ask(rt, support.Q1))
    assert outcome.status == "answered"
    record = rt.ledger.answers("thread-1")[0]
    bridge = Waterfall.model_validate(record.extra["aoc_waterfall"])
    values = [step.value or 0.0 for step in bridge.steps]
    # Demo world: 857,435,000 + 9,000,000 + 48,000,000 - 3,500,000 + 10,923,000 = 921,858,000.
    assert values == [857_435_000.0, 9_000_000.0, 48_000_000.0, -3_500_000.0, 10_923_000.0,
                      921_858_000.0]  # fmt: skip
    assert sum(values[:-1]) == values[-1]
    assert bridge.closes and bridge.max_residual == 0.0
    assert bridge.measure == "ul.total_reserve"
    ledger = rt.ledger.items("thread-1")
    assert all(ledger[step.evidence_id] == step for step in bridge.steps)


def test_no_waterfall_when_the_answer_cites_no_part_of_the_bridge(tmp_path: Path) -> None:
    rt = support.runtime(tmp_path)
    asyncio.run(support.ask(rt, support.Q1))
    record = rt.ledger.answers("thread-1")[0]
    evidence = rt.ledger.items("thread-1")
    ids = [step["evidence_id"] for step in record.extra["aoc_waterfall"]["steps"]]
    facts = {
        "aoc_bridges": {
            "UNIT_LINKED": {
                "run_id": record.extra["aoc_waterfall"]["run_id"],
                "measure": "ul.total_reserve",
                "opening": ids[0],
                "steps": [["Economic", ids[2]]],
                "closing": ids[-1],
                "residual": None,
            }
        }
    }
    assert aoc_waterfall(facts, evidence, {}) is None
    assert aoc_waterfall(facts, evidence, {ids[2]: True}) is not None
    assert aoc_waterfall({}, evidence, {ids[2]: True}) is None
