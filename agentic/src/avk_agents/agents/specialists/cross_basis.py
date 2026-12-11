"""Cross-basis regulatory analyst: offline recipes (plan sections 8.3 and 9.2).

- `crossbasis.ifrs` (row 2): the CSM roll-forward, its closure and its direction.
- `crossbasis.sii` (row 3): the capital (or proxy) movement; a premise the data contradicts is
  reported, not explained.
- `crossbasis.mechanisms` (row 5): mechanism tests X1, X2, X4, X5 and X6 and the bridge
  (`crossbasis.bridge`, each basis with its own unexplained line); only confirmed mechanisms
  are stated, the others are listed as ruled out.
- `ifrs.csm_movement`: the movement walkthrough when "reserves" means the IFRS 17 balances.
"""

from __future__ import annotations

from avk_agents.agents.evidence import (
    analytic_one,
    direction,
    direction_word,
    first,
    row,
    scalar,
    sign,
)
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
# Solvency II lines of the bridge mapping (semantic/crossbasis_map.yaml) by capital module.
BRIDGE_SII = (("capital.equity", "market_equity"), ("capital.interest", "market_interest"))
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
    """Step name -> roll-forward item. A step is named by its `step` filter (interfaces.md
    5.4) or, as actuarial-data labels its book totals, by the `ifrs.csm_bridge.<step>` key."""
    steps: dict[str, EvidenceItem] = {}
    for item in items:
        measure = item.measure or ""
        if measure == "ifrs.csm_bridge" and "step" in item.filters:
            steps[item.filters["step"]] = item
        elif measure.startswith("ifrs.csm_bridge."):
            steps[measure.removeprefix("ifrs.csm_bridge.")] = item
    return steps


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
        work.caveat(
            "The opening and closing capital runs are not comparable without a model-change step."
        )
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
            # The proxy nets a valuation-run figure against a capital-run figure. Runs of
            # different types share one claim only through a verified cross-basis bridge (A8),
            # and none is registered, so the two parts are reported apart and not netted.
            observed = None
            work.finding(
                "Under Solvency II the market-consistent value in force "
                f"{direction_word(vif[2])} by {ph(vif[2])}.",
                items=vif,
                kind="movement",
                direction=direction(vif[2]),
            )
            work.finding(
                f"The cost-of-capital proxy {direction_word(margin[2])} by {ph(margin[2])}.",
                items=margin,
                kind="movement",
                direction=direction(margin[2]),
            )
            work.caveat(
                "The own-funds proxy is the market-consistent value in force less the "
                "cost-of-capital proxy, which come from valuation and capital runs. Without a "
                "verified bridge between those runs its net movement is not reported, so the "
                "premise of the question about own funds is not tested."
            )
        if option == "provisions" and bel is not None and margin is not None:
            observed = bel[2]
            # Valuation and capital runs are different run types: one claim each (A8).
            work.finding(
                "Under Solvency II the market-consistent best-estimate liability "
                f"{direction_word(bel[2])} by {ph(bel[2])}.",
                items=bel,
                kind="movement",
                direction=direction(bel[2]),
            )
            work.finding(
                f"The cost-of-capital proxy {direction_word(margin[2])} by {ph(margin[2])}.",
                items=margin,
                kind="movement",
                direction=direction(margin[2]),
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


async def _bridge(work: Work, steps: dict[str, EvidenceItem], evidence: list[EvidenceItem]) -> None:
    """The bridge of plan 9.2: `crossbasis.bridge` reconciles each basis on its own terms.

    The IFRS 17 side is the CSM roll-forward; the Solvency II side is the capital requirement
    at both dates with the market-risk module movements. Each side keeps its own unexplained
    line, so the bridge never claims the bases agree; its result is also what lets the audit
    accept a claim across the IFRS 17 and capital runs (A8, `facts.from_result`).
    """
    ifrs = [(name, steps[name]) for name in ("opening", *CSM_MOVEMENTS, "closing") if name in steps]
    runs = [work.role("opening_capital"), work.role("closing_capital")]
    totals = [first(evidence, measure="capital.total", run_id=run) if run else None for run in runs]
    if "opening" not in steps or "closing" not in steps or None in totals:
        work.caveat(
            "The cross-basis bridge needs both CSM balances and both capital requirements, so "
            "the line-by-line reconciliation is omitted."
        )
        return
    sii = [("opening", totals[0]), ("closing", totals[1])]
    sii += [(label, item) for key, label in BRIDGE_SII if (item := _delta_of(evidence, key))]
    inputs = [(name, item) for name, item in (*ifrs, *sii) if item is not None]
    result: AnalyticResult = await work.data(
        "run_analytic",
        function="crossbasis.bridge",
        evidence_ids=[item.evidence_id for _, item in inputs],
        params={"labels": [name for name, _ in inputs], "split_at": len(ifrs)},
    )
    unexplained = {
        basis: scalar(analytic_one(result, step="Unexplained", basis=basis))
        for basis in ("ifrs", "sii")
    }
    mapped = [
        item
        for item in result.evidence
        if item.filters.get("basis") == "sii"
        and item.filters.get("step") not in (None, "Opening", "Closing", "Unexplained")
        and scalar(item) is not None
    ]
    if unexplained["ifrs"] is None or unexplained["sii"] is None:
        work.caveat("The cross-basis bridge left a side unreconciled, so it is not reported.")
        return
    work.finding(
        "The cross-basis bridge reconciles each basis on its own terms: the IFRS 17 lines "
        f"account for the CSM movement with {ph(unexplained['ifrs'])} unexplained.",
        items=(unexplained["ifrs"],),
        kind="mechanism",
        topic="bridge-x1",  # cites the CSM release passage (methodology REGULATORY x1)
    )
    if mapped:
        line = mapped[0]
        work.finding(
            f"On the Solvency II side, the {line.filters['step'].lower()} line of the bridge "
            f"accounts for {ph(line)} of the capital movement, and {ph(unexplained['sii'])} "
            "is not mapped to a line of the bridge.",
            items=(line, unexplained["sii"]),
            kind="mechanism",
            topic="bridge-x5",  # cites the market-risk capital passage (x5)
        )
    else:
        work.finding(
            f"On the Solvency II side, {ph(unexplained['sii'])} of the capital movement is not "
            "mapped to a line of the bridge.",
            items=(unexplained["sii"],),
            kind="mechanism",
            topic="bridge-x5",
        )
    work.caveat(
        "The capital runs do not separate new business, experience and assumption changes, so "
        "on the Solvency II side the bridge maps only the market-risk modules and the rest "
        "stays in its unexplained line."
    )


async def crossbasis_mechanisms(work: Work) -> None:
    evidence = list(work.evidence.values())
    steps = csm_steps(evidence)
    movements = [(name, steps[name]) for name in CSM_MOVEMENTS if name in steps]
    if len(movements) >= 2:
        by_name = dict(movements)
        ranking = await rank(work, list(by_name.values()), list(by_name))
        top_name, top, tied = top_driver(ranking, by_name)
        release = steps.get("release")
        if top_name == "release" and not tied and release is not None and sign(release) < 0:
            work.finding(
                f"Profit recognition: the CSM release, {ph(release)}, is the largest "
                "roll-forward movement, so the CSM runs off as service is provided even when "
                "experience is as expected. Solvency II defers no profit, so expected future "
                "profit is in own funds from the start.",
                items=(release,),
                kind="mechanism",
                direction="decrease",
                topic="x1",
            )
        else:
            work.finding(
                "Profit recognition does not dominate: the CSM release is not the largest "
                "roll-forward movement.",
                items=(top,) if top is not None else (),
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
            "approach, excludes market stresses, so the bases need not move together.",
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
        labelled = {work.label(key): item for key, item in modules}
        ranking = await rank(work, list(labelled.values()), list(labelled))
        top_name, top, tied = top_driver(ranking, labelled)
        if top_name is not None and top is not None and not tied:
            top_key = next((key for key, _ in modules if work.label(key) == top_name), "")
            market = top_key in MARKET_MODULES
            text = (
                f"The largest movement among the capital modules is in "
                f"{top_name.lower()}, {ph(top)}"
            )
            if market:
                work.finding(
                    text + ": market-risk capital grows with fund values even while the CSM "
                    "runs off.",
                    items=(top,),
                    kind="mechanism",
                    direction=direction(top),
                    topic="x5",
                )
            else:
                work.finding(text + ".", items=(top,), kind="mechanism", topic="x5", ruled_out=True)
    await _bridge(work, steps, evidence)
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
        by_name = dict(movements)
        ranking = await rank(work, list(by_name.values()), list(by_name))
        top_name, top, tied = top_driver(ranking, by_name)
        if top_name is not None and top is not None and not tied:
            name = STEP_WORDS.get(top_name, "the largest step")
            work.finding(
                f"The primary driver is the {name} step, at {ph(top)}.",
                items=(top,),
                kind="driver",
                rank=1,
                direction=direction(top),
                topic="csm",
            )
    if not waterfall.closes:
        work.caveat("The CSM roll-forward does not close within tolerance in every group.")
