"""Cross-basis regulatory analyst: offline recipes (plan sections 8.3 and 9.2).

- `crossbasis.ifrs` (row 2): the CSM roll-forward, its closure and its direction.
- `crossbasis.sii` (row 3): the capital (or proxy) movement; a premise the data contradicts is
  reported, not explained.
- `crossbasis.mechanisms` (row 5): mechanism tests X1, X2, X4, X5 and X6 and the bridge; only
  confirmed mechanisms are stated, the others are listed as ruled out.
- `ifrs.csm_movement`: the movement walkthrough when "reserves" means the IFRS 17 balances.
"""

from __future__ import annotations

from avk_agents.agents.evidence import (
    analytic_items,
    analytic_one,
    direction,
    direction_word,
    row,
    scalar,
    sign,
)
from avk_agents.agents.gateway import ToolCallFailed
from avk_agents.agents.specialists.aoc import rank, top_driver
from avk_agents.agents.specialists.base import Work
from avk_agents.agents.text import placeholder as ph
from avk_agents.schemas.data import Waterfall
from avk_agents.schemas.provenance import EvidenceItem
from avk_agents.schemas.tools import AnalyticResult, ComparisonResult

CSM_MOVEMENTS = ("new_business", "interest", "experience", "assumptions", "release")
STEP_WORDS = {
    "new_business": "new business",
    "interest": "interest accretion",
    "experience": "experience",
    "assumptions": "assumption changes",
    "release": "release",
}
MARKET_MODULES = (
    "capital.interest",
    "capital.equity",
    "capital.interest_up",
    "capital.interest_down",
)
OPTION_WORDS = {
    "scr": "the capital requirement",
    "own_funds": "the own-funds proxy",
    "provisions": "the technical-provisions proxy",
}


def _premise(work: Work, basis: str, observed: EvidenceItem | None, what: str) -> None:
    claimed = work.scope.get("premise", {}).get(basis)
    if claimed is None or observed is None:
        return
    seen = direction(observed)
    if seen != claimed:
        work.finding(
            f"The evidence does not support the premise of the question for {what}: it "
            f"{direction_word(observed, 'rose', 'fell', 'did not move')} by {ph(observed)}, "
            "so that movement is not explained as asked.",
            items=(observed,),
            kind="caveat",
            direction=seen,
            topic="premise",
        )


async def _waterfall(work: Work, run_id: str, group_by: list[str]) -> Waterfall:
    result: Waterfall = await work.data(
        "get_rollforward", run_id=run_id, balance="csm", group_by=group_by
    )
    return result


def csm_steps(items: list[EvidenceItem]) -> dict[str, EvidenceItem]:
    return {
        item.filters["step"]: item
        for item in items
        if item.measure == "ifrs.csm_bridge" and "step" in item.filters
    }


async def crossbasis_ifrs(work: Work) -> None:
    rollforward = work.role("rollforward")
    if rollforward is None:
        work.fail("no IFRS 17 roll-forward run in scope")
        return
    waterfall = await _waterfall(work, rollforward, ["Product", "portfolio"])
    steps = csm_steps(list(waterfall.steps))
    opening, closing = steps.get("opening"), steps.get("closing")
    if opening is None or closing is None:
        work.fail("the roll-forward has no opening or closing step")
        return
    result: AnalyticResult = await work.data(
        "run_analytic",
        function="attribution.delta",
        evidence_ids=[opening.evidence_id, closing.evidence_id],
        params={},
    )
    delta = scalar(analytic_one(result))
    if delta is not None:
        work.finding(
            f"Under IFRS 17 the CSM {direction_word(delta)} by {ph(delta)} over the "
            f"roll-forward, from {ph(opening)} to {ph(closing)}.",
            items=(delta, opening, closing),
            kind="movement",
            direction=direction(delta),
        )
        _premise(work, "ifrs17", delta, "the IFRS 17 CSM")
    if waterfall.closes:
        work.finding(
            "The CSM roll-forward closes: in every group the opening balance plus the "
            "movements equals the closing balance within the value tolerance.",
            items=tuple(waterfall.steps),
            kind="identity",
            topic="csm",
        )
    else:
        work.caveat("The CSM roll-forward does not close within tolerance in every group.")
    if not waterfall.release_sign_holds:
        work.caveat("Some roll-forward rows store the release with the opposite sign.")
    for measure in work.task.expected_evidence:
        await work.data("get_measure", run_id=rollforward, measure=measure)


async def crossbasis_sii(work: Work) -> None:
    opening, closing = work.role("opening"), work.role("closing")
    option = work.task.inputs.get("option", "scr")
    if opening is None or closing is None:
        work.fail("no pair of capital runs in scope")
        return
    capital = [key for key in work.task.expected_evidence if key.startswith("capital.")]
    comparison: ComparisonResult = await work.data(
        "compare_runs", run_a=opening, run_b=closing, measures=capital
    )
    total = row(comparison, "capital.total")
    if not comparison.comparable:
        work.caveat("The two capital runs are not comparable without a model-change step.")
    observed: EvidenceItem | None = total[2] if total is not None else None
    if total is not None and option == "scr":
        work.finding(
            f"Under Solvency II the capital requirement {direction_word(total[2])} by "
            f"{ph(total[2])}, from {ph(total[0])} to {ph(total[1])}.",
            items=total,
            kind="movement",
            direction=direction(total[2]),
        )
    open_val, close_val = work.role("opening_valuation"), work.role("closing_valuation")
    margin = row(comparison, "capital.risk_margin_proxy")
    if option != "scr" and open_val and close_val:
        mc = [key for key in work.task.expected_evidence if not key.startswith("capital.")]
        valuation: ComparisonResult = await work.data(
            "compare_runs", run_a=open_val, run_b=close_val, measures=mc
        )
        vif = next((row(valuation, key) for key in mc if key.endswith(".vif")), None)
        bel = next((row(valuation, key) for key in mc if key.endswith("mc_bel")), None)
        if option == "own_funds" and vif is not None and margin is not None:
            proxies: list[EvidenceItem] = []
            for side in (0, 1):
                derived: AnalyticResult = await work.data(
                    "run_analytic",
                    function="attribution.delta",
                    evidence_ids=[margin[side].evidence_id, vif[side].evidence_id],
                    params={},
                )
                item = scalar(analytic_one(derived))
                if item is not None:
                    proxies.append(item)
            if len(proxies) == 2:
                moved: AnalyticResult = await work.data(
                    "run_analytic",
                    function="attribution.delta",
                    evidence_ids=[proxies[0].evidence_id, proxies[1].evidence_id],
                    params={},
                )
                observed = scalar(analytic_one(moved))
                if observed is not None:
                    work.finding(
                        "Under Solvency II the own-funds proxy (market-consistent value in force "
                        f"less the cost-of-capital proxy) {direction_word(observed)} by "
                        f"{ph(observed)}.",
                        items=(observed, *proxies),
                        kind="movement",
                        direction=direction(observed),
                    )
        if option == "provisions" and bel is not None and margin is not None:
            observed = bel[2]
            work.finding(
                "Under Solvency II the market-consistent best-estimate liability "
                f"{direction_word(bel[2])} by {ph(bel[2])} and the cost-of-capital proxy "
                f"{direction_word(margin[2])} by {ph(margin[2])}.",
                items=(*bel, *margin),
                kind="movement",
                direction=direction(bel[2]),
            )
    work.caveat(
        "The Solvency II side is a liability-side proxy: assets and own funds are not modelled."
    )
    _premise(work, "solvency_ii", observed, OPTION_WORDS.get(option, "the Solvency II measure"))


def _delta_of(items: list[EvidenceItem], measure: str) -> EvidenceItem | None:
    for item in items:
        if item.measure == measure and len(item.provenance.run_ids) == 2:
            if item.provenance.function and item.provenance.function.endswith("delta"):
                return item
    return None


async def crossbasis_mechanisms(work: Work) -> None:
    evidence = list(work.evidence.values())
    steps = csm_steps(evidence)
    movements = [(name, steps[name]) for name in CSM_MOVEMENTS if name in steps]
    if len(movements) >= 2:
        ranking = await rank(work, [item for _, item in movements], [name for name, _ in movements])
        top, share, _ = top_driver(ranking)
        release = steps.get("release")
        if (
            top is not None
            and share is not None
            and release is not None
            and top.filters.get("driver") == "release"
            and sign(release) < 0
        ):
            work.finding(
                f"Profit recognition: the CSM release, {ph(release)}, is the largest "
                f"roll-forward movement, {ph(share, 'pct')} of the gross movement, so the CSM "
                "runs off as service is provided even when experience is as expected. Solvency "
                "II defers no profit, so expected future profit is in own funds from the start.",
                items=(release, top, share),
                kind="mechanism",
                direction="decrease",
                topic="x1",
            )
        else:
            work.finding(
                "Profit recognition does not dominate: the CSM release is not the largest "
                "roll-forward movement.",
                items=tuple(item for item in (top, share) if item is not None),
                kind="mechanism",
                topic="x1",
                ruled_out=True,
            )
    experience, assumptions = steps.get("experience"), steps.get("assumptions")
    if experience is not None and assumptions is not None:
        if sign(assumptions) == 0:
            work.finding(
                f"Assumption changes did not adjust the CSM ({ph(assumptions)}), because the "
                f"prior and closing assumptions are the same; experience adjusted it by "
                f"{ph(experience)}. Under Solvency II the same changes go straight to the "
                "best-estimate liability and, through the stresses, to the capital requirement.",
                items=(assumptions, experience),
                kind="mechanism",
                topic="x2",
            )
        else:
            work.finding(
                f"Changes that relate to future service adjusted the CSM rather than profit: "
                f"assumptions by {ph(assumptions)} and experience by {ph(experience)}. Under "
                "Solvency II they go straight to the best-estimate liability and the capital "
                "requirement.",
                items=(assumptions, experience),
                kind="mechanism",
                topic="x2",
            )
    margin = _delta_of(evidence, "capital.risk_margin_proxy")
    if margin is not None:
        work.finding(
            f"The Solvency II cost-of-capital proxy {direction_word(margin)} by {ph(margin)}; "
            "the IFRS 17 risk adjustment follows its own method and, under the variable fee "
            "approach, excludes market stresses, so the two need not move together.",
            items=(margin,),
            kind="mechanism",
            direction=direction(margin),
            topic="x4",
        )
    modules = [
        (key, item)
        for key in sorted(
            {e.measure for e in evidence if e.measure and e.measure.startswith("capital.")}
        )
        if key not in ("capital.total", "capital.diversified", "capital.risk_margin_proxy")
        and (item := _delta_of(evidence, key)) is not None
    ]
    if len(modules) >= 2:
        ranking = await rank(
            work, [item for _, item in modules], [work.label(key) for key, _ in modules]
        )
        top, share, _ = top_driver(ranking)
        if top is not None and share is not None:
            top_key = next(
                (key for key, item in modules if work.label(key) == top.filters.get("driver")), ""
            )
            market = top_key in MARKET_MODULES
            text = (
                f"The largest movement among the capital modules is in "
                f"{top.filters.get('driver', 'one module').lower()}, {ph(top)}, "
                f"{ph(share, 'pct')} of their gross movement"
            )
            if market:
                work.finding(
                    text + ": market-risk capital grows with fund values even while the CSM "
                    "runs off.",
                    items=(top, share),
                    kind="mechanism",
                    direction=direction(top),
                    topic="x5",
                )
            else:
                work.finding(
                    text + ".", items=(top, share), kind="mechanism", topic="x5", ruled_out=True
                )
    try:
        bridge: AnalyticResult = await work.data(
            "run_analytic",
            function="crossbasis.bridge",
            evidence_ids=[item.evidence_id for _, item in movements]
            + [item.evidence_id for item in (margin,) if item is not None]
            + [item.evidence_id for _, item in modules],
            params={"option": work.task.inputs.get("option", "scr")},
        )
        unexplained = [
            item for item in analytic_items(bridge, line="unexplained") if scalar(item) is not None
        ]
        if unexplained:
            work.finding(
                "The bridge leaves "
                + " and ".join(ph(item) for item in unexplained)
                + " unexplained, shown rather than hidden.",
                items=tuple(unexplained),
                kind="identity",
                topic="bridge",
            )
    except ToolCallFailed as failed:
        work.caveat(
            "The cross-basis bridge analytic is not available here "
            f"({failed.error.code.replace('_', ' ')}), so the reconciliation table is omitted."
        )
    work.caveat(
        "The volatility adjustment and the regulatory curve are not modelled, so they are not "
        "part of this comparison.",
        topic="x6",
    )


async def ifrs_csm_movement(work: Work) -> None:
    rollforward = work.role("rollforward")
    if rollforward is None:
        work.fail("no IFRS 17 roll-forward run in scope")
        return
    waterfall = await _waterfall(work, rollforward, ["Product"])
    steps = csm_steps(list(waterfall.steps))
    opening, closing = steps.get("opening"), steps.get("closing")
    if opening is None or closing is None:
        work.fail("the roll-forward has no opening or closing step")
        return
    result: AnalyticResult = await work.data(
        "run_analytic",
        function="attribution.delta",
        evidence_ids=[opening.evidence_id, closing.evidence_id],
        params={},
    )
    delta = scalar(analytic_one(result))
    if delta is not None:
        work.finding(
            f"The CSM {direction_word(delta)} by {ph(delta)} over the roll-forward.",
            items=(delta, opening, closing),
            kind="movement",
            direction=direction(delta),
        )
    movements = [(name, steps[name]) for name in CSM_MOVEMENTS if name in steps]
    if len(movements) >= 2:
        ranking = await rank(work, [item for _, item in movements], [name for name, _ in movements])
        top, share, tied = top_driver(ranking)
        if top is not None and share is not None and not tied:
            name = STEP_WORDS.get(top.filters.get("driver", ""), "the largest step")
            work.finding(
                f"The primary driver is the {name} step, at {ph(top)}, which is "
                f"{ph(share, 'pct')} of the gross movement.",
                items=(top, share),
                kind="driver",
                rank=1,
                direction=direction(top),
                topic="csm",
            )
    if not waterfall.closes:
        work.caveat("The CSM roll-forward does not close within tolerance in every group.")
