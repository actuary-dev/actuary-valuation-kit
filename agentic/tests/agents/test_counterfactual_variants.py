"""Q3 counterfactuals on reviewer-registered template variants (plan 9.3, rows 7 and 8).

The invented world registers two variants of the closing template: one without the maturity
guarantee (N3) and one without dynamic lapse (N4). Each gets its own one-at-a-time ladder, and
the answer names a mechanism only when switching it off moves the asymmetry ratio beyond parity.
No model, network or engine.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway
from avk_agents.agents.offline.synthesiser import ruled_out, topics
from avk_agents.agents.state import current_findings

from . import support

pytestmark = pytest.mark.integration


def test_variant_counterfactuals_name_only_the_mechanisms_that_move_the_ratio(
    tmp_path: Path,
) -> None:
    """Hand calculation on the world's liabilities, factor 1 - 2.5 s - c s^2 at s = -/+0.01:

    - official (c = 45): moves +2.05 % and -2.95 %, ratio 2.05 / 2.95 = 0.6949;
    - without the guarantee (c = 30): +2.20 % and -2.80 %, ratio 2.20 / 2.80 = 0.7857, so the
      guarantee's one-at-a-time share is 0.6949 - 0.7857 = -0.0908, shown as -0.09x;
    - without dynamic lapse (c = 45): the same ladder, a share of exactly zero, ruled out;
    - without the days-based floor (c = 10): ratio 2.4 / 2.6 = 0.9231, share -0.23x.
    """
    world = DemoWorld(variants={"N3": 30.0, "N4": 45.0})
    rt = support.runtime(tmp_path, WorldGateway(world))
    outcome = asyncio.run(support.ask(rt, support.Q3))

    assert outcome.status == "answered", outcome.state.get("reason")
    kinds = [i["kind"] for i in outcome.interrupts]
    assert kinds.count("approve_compute") == 1
    assert kinds.count("approve_override") == 3  # the floor, the guarantee, dynamic lapse
    report = outcome.state["audit"]
    assert report.verdict == "pass", [c for c in report.checks if not c.passed]

    state = outcome.state
    mechanisms = [f for f in current_findings(state) if f.kind == "mechanism"]  # type: ignore[arg-type]
    named = {t for f in mechanisms if not ruled_out(f) for t in topics(f)}
    excluded = {t for f in mechanisms if ruled_out(f) for t in topics(f)}
    assert {"floor", "n3"} <= named and "n4" not in named
    assert "n4" in excluded

    markdown = outcome.state["markdown"]
    assert "the guarantee accounts for -0.09× of the ratio" in markdown
    assert "the floor accounts for -0.23× of the ratio" in markdown
    assert "so dynamic lapse does not drive the asymmetry at the tested shocks" in markdown


def test_variants_are_never_the_official_template(tmp_path: Path) -> None:
    """A variant has no official run, so the ladder still starts from the official closing
    valuation; only the counterfactual ladders use the variants."""
    world = DemoWorld(variants={"N3": 30.0})
    rt = support.runtime(tmp_path, WorldGateway(world))
    outcome = asyncio.run(support.ask(rt, support.Q3))
    assert outcome.status == "answered", outcome.state.get("reason")
    ladders = [
        r
        for r in outcome.state["compute"].values()
        if r.tool == "submit_shock_ladder" and not r.override
    ]
    assert [r.request["base"]["template_id"] for r in ladders] == ["ul-valuation-closing@v"]
    variants = [
        r.request["base"]["template_id"]
        for r in outcome.state["compute"].values()
        if r.override_detail.get("switches_off")
    ]
    assert variants == [DemoWorld.variant_template("N3")]
