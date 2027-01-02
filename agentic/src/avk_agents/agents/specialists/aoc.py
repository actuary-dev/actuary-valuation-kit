"""AoC analyst: offline recipes for the movement walkthrough (plan sections 8.3 and 9.1).

- `movement.size` (rows 2 to 4): size and split the movement with `compare_runs`, check the
  identities at both valuations, measure the floor bite, and rank the component movements.
- `movement.attribute` (row 5): attribute by policy status and dimension.
- `movement.chain` (rows 7 to 10): request a chained AoC, then check that the chain reproduces
  both official runs (A6), telescope it and rank its steps; the top step is the primary driver.
- `capital.movement`: the capital variant of the same question.
"""

from __future__ import annotations

from typing import Any

from avk_agents.agents.evidence import (
    analytic_items,
    analytic_one,
    direction,
    direction_word,
    first,
    movement_phrase,
    row,
    scalar,
    sign,
)
from avk_agents.agents.facts import REPRODUCTION, chain, lineage
from avk_agents.agents.gateway import ToolCallFailed
from avk_agents.agents.specialists.base import Work
from avk_agents.agents.text import phrase
from avk_agents.agents.text import placeholder as ph
from avk_agents.schemas.engine import AocRequest, AocResult, AocStep
from avk_agents.schemas.provenance import EvidenceItem
from avk_agents.schemas.tools import (
    AnalyticResult,
    AttributionResult,
    ComparisonResult,
    TemplateRef,
)

AOC_STEPS = (
    AocStep(name="Data roll-forward", switch_to_closing=("valuation_date_and_policy_data",)),
    AocStep(name="Economic", switch_to_closing=("economic",)),
    AocStep(name="Demographic", switch_to_closing=("demographic",)),
    AocStep(name="Expense and parameters", switch_to_closing=("expense", "product_parameters")),
)
MATERIALITY = 0.05
STATUS_WORDS = {
    "stayer": "in-force policies",
    "new": "new business",
    "exit": "exits",
    "all": "all policies",
}


async def rank(work: Work, items: list[EvidenceItem], names: list[str]) -> AnalyticResult:
    result: AnalyticResult = await work.data(
        "run_analytic",
        function="attribution.rank_drivers",
        evidence_ids=[item.evidence_id for item in items],
        params={"labels": names, "materiality": MATERIALITY},
    )
    return result


def top_driver(
    result: AnalyticResult, movements: dict[str, EvidenceItem]
) -> tuple[str | None, EvidenceItem | None, list[str]]:
    """(rank-one driver, its movement item, names tied for first).

    The answer cites the movement itself; its rank reaches the audit as a fact taken from
    this ranking (`driver_ranks`, A5), never from the draft.
    """
    top = analytic_one(result, rank="1")
    tied = [
        item.filters.get("driver", "")
        for item in analytic_items(result, rank="1")
        if item.filters.get("tied") == "true"
    ]
    name = top.filters.get("driver") if top is not None else None
    return name, movements.get(name or ""), tied


def ranked(result: AnalyticResult, movements: dict[str, EvidenceItem]) -> list[tuple[int, str]]:
    """(rank, driver) of the material drivers below rank one, in rank order."""
    out = []
    for item in analytic_items(result):
        name, rank = item.filters.get("driver", ""), item.filters.get("rank", "")
        if (
            item.filters.get("material") == "true"
            and rank.isdecimal()
            and rank != "1"
            and name in movements
        ):
            out.append((int(rank), name))
    return sorted(out)


async def movement_size(work: Work) -> None:
    opening, closing = work.role("opening"), work.role("closing")
    headline = work.task.inputs["headline"]
    if opening is None or closing is None:
        work.fail("opening or closing run missing from scope")
        return
    measures = list(work.task.expected_evidence)
    comparison: ComparisonResult = await work.data(
        "compare_runs", run_a=opening, run_b=closing, measures=measures
    )
    found = row(comparison, headline)
    if found is None:
        work.fail(f"compare_runs returned no row for {headline}")
        return
    a, b, delta = found
    pct: AnalyticResult = await work.data(
        "run_analytic",
        function="attribution.pct_change",
        evidence_ids=[a.evidence_id, b.evidence_id],
        params={},
    )
    pct_item = scalar(analytic_one(pct))
    label = phrase(work.label(headline))
    movement = f"Between the opening and closing valuations the {label} {movement_phrase(delta)}"
    if pct_item is not None and sign(delta):
        if sign(pct_item) == sign(delta):
            relative = direction_word(pct_item, "an increase", "a decrease")
            movement += f". This was {relative} of {ph(pct_item, 'pct:abs')} relative to opening"
        else:
            movement += f" (a relative change of {ph(pct_item, 'pct')})"
    if scalar(b) is not None:
        movement += f". At the closing valuation it is {ph(b)}"
        if work.run.runtime.semantic.measures[headline].column == "MCEV_BEL_BE":
            movement += (
                ". A positive amount means that the policies are expected to bring in more than "
                "they pay out"
            )
    work.finding(movement + ".", items=(a, b, delta), kind="movement", direction=direction(delta))
    if not comparison.comparable:
        work.caveat(
            "The opening and closing runs differ in engine build, kernel identity or template "
            "lineage, so part of the movement is a model change."
        )

    # Identities at both valuations (row 3).
    semantic = work.run.runtime.semantic
    residuals: list[EvidenceItem] = []
    holds = True
    for key in measures:
        measure = semantic.measures.get(key)
        if measure is None or not measure.identity:
            continue
        for side in (0, 1):
            total = row(comparison, key)
            parts = [row(comparison, component) for component in measure.identity]
            if total is None or any(part is None for part in parts):
                continue
            items = [total[side], *(part[side] for part in parts if part is not None)]
            check: AnalyticResult = await work.data(
                "run_analytic",
                function="identities.check_sum",
                evidence_ids=[item.evidence_id for item in items],
                params={},
            )
            residual = analytic_one(check, component="residual")
            if residual is not None:
                residuals.append(residual)
                holds = holds and residual.filters.get("holds") == "true"
    if residuals:
        closing_residuals = " and ".join(ph(item) for item in residuals[1::2] or residuals)
        if holds:
            # The closure proofs of check_sum are keyed by these totals (agents/facts.py).
            work.finding(
                f"The {label} equals the sum of its components at both valuations, within the "
                "value tolerance, so the split is safe to use.",
                items=(a, b),
                kind="identity",
                topic="reserve",
            )
        else:
            work.caveat(
                f"The {label} does not equal the sum of its components within the value "
                f"tolerance (closing residuals {closing_residuals}); the split is not used.",
                topic="reserve",
            )

    # Floor bite at both valuations (row 4).
    reserves = _floor_pair(work, measures)
    if reserves is not None:
        held_key, unfloored_key = reserves
        held, unfloored = row(comparison, held_key), row(comparison, unfloored_key)
        if held is not None and unfloored is not None:
            bites: list[EvidenceItem | None] = []
            for side in (1, 0):
                result: AnalyticResult = await work.data(
                    "run_analytic",
                    function="floors.bite",
                    evidence_ids=[held[side].evidence_id, unfloored[side].evidence_id],
                    params={},
                )
                bites.append(scalar(analytic_one(result)))
            close_bite, open_bite = bites
            if close_bite is not None and open_bite is not None:
                work.finding(
                    f"Within the general-fund reserve, the floors held back {ph(close_bite)} at "
                    f"the closing valuation, against {ph(open_bite)} at the opening valuation.",
                    items=(close_bite, open_bite),
                    kind="mechanism",
                    topic="floor",
                )

    # Which component moved most (no "primary driver" claim: that is the chain's).
    top_level = [
        c for c in (semantic.measures[headline].identity if headline in semantic.measures else ())
    ]
    deltas = [row(comparison, key) for key in top_level]
    if len(top_level) >= 2 and all(d is not None for d in deltas):
        items = [d[2] for d in deltas if d is not None]
        names = [work.label(key) for key in top_level]
        movements = dict(zip(names, items, strict=True))
        ranking = await rank(work, items, names)
        top_name, top, tied = top_driver(ranking, movements)
        if tied:
            work.finding(
                "By component, the movements of "
                + " and ".join(phrase(t) for t in tied)
                + " tie for the largest.",
                items=tuple(movements[t] for t in tied if t in movements),
                kind="driver",
                rank=1,
            )
        elif top_name is not None and top is not None:
            work.finding(
                f"By component, most of the movement is in the {phrase(top_name)}: {ph(top)}.",
                items=(top,),
                kind="driver",
                rank=1,
                direction=direction(top),
            )
            unit = first(work.evidence.values(), measure=top_level[0], run_id=closing)
            total_b = b
            if unit is not None and "unit" in top_level[0]:
                ratio: AnalyticResult = await work.data(
                    "run_analytic",
                    function="ratios.book_ratio",
                    evidence_ids=[unit.evidence_id, total_b.evidence_id],
                    params={"numerators": 1},
                )
                share_of_total = scalar(analytic_one(ratio))
                if share_of_total is not None:
                    work.finding(
                        f"The {phrase(work.label(top_level[0]))} makes up "
                        f"{ph(share_of_total, 'pct')} of the closing {label}, so the movement "
                        "follows fund values.",
                        items=(share_of_total,),
                        kind="mechanism",
                        topic="unit",
                    )


def _floor_pair(work: Work, measures: list[str]) -> tuple[str, str] | None:
    semantic = work.run.runtime.semantic
    for measure in semantic.measures.values():
        if (
            measure.kind == "derived"
            and measure.function == "floors.bite"
            and len(measure.inputs) == 2
            and all(key in measures for key in measure.inputs)
        ):
            return measure.inputs[0], measure.inputs[1]
    return None


async def movement_attribute(work: Work) -> None:
    opening, closing = work.role("opening"), work.role("closing")
    headline = work.task.inputs["headline"]
    if opening is None or closing is None:
        work.fail("opening or closing run missing from scope")
        return
    min_cell = 10
    for dimension in ("variant_id", "portfolio"):
        result: AttributionResult = await work.data(
            "attribute_movement",
            run_a=opening,
            run_b=closing,
            measure=headline,
            dimension=dimension,
            top_n=10,
            min_cell=min_cell,
        )
        if not result.seriatim_reconciles:
            work.caveat(
                "The seriatim rows do not reconcile to the aggregate at the seriatim step, so "
                f"the drill-down by {dimension.replace('_', ' ')} is indicative only."
            )
        top = min(result.contributions, key=lambda c: c.rank, default=None)
        sentences: list[str] = []
        items: list[EvidenceItem] = [result.total]
        if top is not None:
            group = (
                "the merged group"
                if top.key == "other"
                else f"{STATUS_WORDS.get(top.status, top.status)} in `{top.key}`"
            )
            label = dimension.replace("_", " ").removesuffix(" id")
            sentences.append(
                f"By {label}, the largest contribution comes from {group}, "
                f"at {ph(top.contribution)}."
            )
            items.append(top.contribution)
        parts: list[str] = []
        if result.other_attributable is not None:
            parts.append(f"{ph(result.other_attributable)} is in other groups outside the list")
            items.append(result.other_attributable)
        if result.suppressed is not None:
            if result.suppressed_policies is not None and result.suppressed_policies >= min_cell:
                parts.append(f"{ph(result.suppressed)} is in groups too small to name")
                items.append(result.suppressed)
            else:
                parts.append("the movement is in groups too small to name")
        if result.seriatim_reconciles and result.closes:
            parts.append("the groups reconcile to the movement")
        elif result.closes is False or not result.seriatim_reconciles:
            parts.append(f"{ph(result.unexplained)} is unresolved")
            items.append(result.unexplained)
            if result.seriatim_reconciles:
                work.caveat("The drill-down leaves an unresolved movement beyond value tolerance.")
        else:
            parts.append(f"{ph(result.unexplained)} falls outside the listed groups")
            items.append(result.unexplained)
        if parts:
            detail = (
                " and ".join((", ".join(parts[:-1]), parts[-1])) if len(parts) > 1 else parts[0]
            )
            sentences.append(detail[:1].upper() + detail[1:] + ".")
        if sentences:
            work.finding(
                " ".join(sentences),
                items=tuple(items),
                kind="movement",
                direction=direction(top.contribution) if top is not None else None,
            )
    work.caveat(
        "The seriatim drill-down reconciles at the seriatim step while the headline figure is "
        "the reported valuation-date step."
    )


async def _templates(work: Work) -> tuple[str, str] | None:
    """(opening, closing) template ids for the task's runs, from the registered templates."""
    templates: list[TemplateRef] = await work.engine("list_templates", product=work.product)
    opening, closing = work.role("opening"), work.role("closing")
    by_run = {t.source_run_id: t.template_id for t in templates if t.source_run_id}
    if opening in by_run and closing in by_run:
        return by_run[opening], by_run[closing]
    return None


async def movement_chain(work: Work) -> None:
    requests = work.my_compute()
    if not requests:
        pair = await _templates(work)
        if pair is None:
            work.caveat(
                "The change was not split by cause. That takes more runs of these "
                "valuations, and no run template is registered for them."
            )
            return
        request = AocRequest(
            opening_template_id=pair[0],
            closing_template_id=pair[1],
            steps=AOC_STEPS,
        )
        await work.request_compute(
            "submit_aoc",
            request,
            f"Chained analysis of change for {work.product}: separate economic and assumption "
            "effects",
        )
        return
    done = requests[-1]
    if done.status == "rejected":
        work.caveat(
            "The chained analysis of change was not approved, so market returns cannot be "
            "separated from persistency for in-force policies."
        )
        return
    if done.status != "completed":
        # The job's error text stays in the event log: it may carry digits (P1).
        work.caveat(f"The chained analysis of change did not complete ({done.status}).")
        return
    runs, names = await chain_steps(work, done.job_id, done.completed_runs)
    await analyse_chain(work, runs, names)


async def chain_steps(
    work: Work, job_id: str | None, completed: tuple[dict[str, Any], ...]
) -> tuple[list[str], list[str]]:
    """(run per chain position S0..Sn, step name per movement) of a completed AoC job.

    The job's completed runs are its distinct runs in job order, not chain order (the server
    runs the official runs first, and a step that changes nothing is the same run as the one
    before it), so the order and the step names come from `get_aoc_result`. Without it, the
    completed runs are taken as the chain and named by the requested steps.
    """
    if job_id is not None:
        try:
            result: AocResult = await work.engine("get_aoc_result", job_id=job_id)
        except ToolCallFailed:
            pass
        else:
            steps = sorted(result.steps, key=lambda step: step.index)
            return [step.run_id for step in steps], [step.name for step in steps[1:]]
    runs = [str(ref["run_id"]) for ref in completed]
    return runs, [step.name for step in AOC_STEPS][: max(len(runs) - 1, 0)]


async def analyse_chain(work: Work, runs: list[str], names: list[str] | None = None) -> None:
    """Rows 7 to 10 of plan 9.1: reproduce both official runs (A6), telescope, rank.

    `runs` holds one run per chain position (a step that changes nothing repeats the run
    before it) and `names` one step name per movement."""
    headline = work.task.inputs["headline"]
    opening, closing = work.role("opening"), work.role("closing")
    if opening is None or closing is None or len(runs) < 2:
        work.fail("the chain or its official runs are missing")
        return
    if names is None:
        names = [step.name for step in AOC_STEPS][: len(runs) - 1]
    proofs: list[tuple[str, str, str]] = []
    for which, candidate, official in (
        ("opening", runs[0], opening),
        ("closing", runs[-1], closing),
    ):
        comparison: ComparisonResult = await work.data(
            "compare_runs", run_a=official, run_b=candidate, measures=[headline]
        )
        parity = next((r.parity for r in comparison.rows if r.measure == headline), None)
        verdict = REPRODUCTION.get(parity.verdict, "different") if parity else "different"
        proofs.append((candidate, official, verdict))
        if verdict == "different":
            work.caveat(
                f"The chain does not reproduce the official {which} run within parity, so it "
                "would explain different numbers; no attribution is reported from it."
            )
            return
    distinct = list(dict.fromkeys(runs))
    work.fact(
        chain(
            "aoc",
            distinct,
            {"official_opening": opening, "official_closing": closing},
            proofs,
            product=work.product,
        )
    )
    # The chain is materialised from the official runs' templates: one lineage (A8).
    work.fact(lineage([opening, closing, *distinct]))
    by_run: dict[str, EvidenceItem] = {}
    for run_id in distinct:
        items: list[EvidenceItem] = await work.data("get_measure", run_id=run_id, measure=headline)
        if not items:
            work.fail(f"no {headline} on chain run {run_id}")
            return
        by_run[run_id] = items[0]
    values = [by_run[run_id] for run_id in runs]
    sequential: AnalyticResult = await work.data(
        "run_analytic",
        function="attribution.sequential",
        evidence_ids=[item.evidence_id for item in values],
        # One label per input run: the opening run, then each step (actuarial-data labels).
        params={"labels": ["Opening", *names]},
    )
    found = {name: analytic_one(sequential, step=name) for name in names}
    movements = {name: item for name, item in found.items() if item is not None}
    residual = analytic_one(sequential, step="Unexplained")
    if residual is not None and residual.filters.get("telescopes") != "true":
        work.caveat("The step movements do not telescope to the total within tolerance.")
        return
    steps = list(movements)
    work.fact(
        {
            "aoc_bridges": {
                work.product: {
                    "run_id": closing,
                    "measure": headline,
                    "opening": values[0].evidence_id,
                    "steps": [[name, movements[name].evidence_id] for name in steps],
                    "closing": values[-1].evidence_id,
                    "residual": residual.evidence_id if residual is not None else None,
                    "runs": len(distinct),
                }
            }
        }
    )
    ranking = await rank(work, [movements[name] for name in steps], steps)
    top_name, top, tied = top_driver(ranking, movements)
    if tied:
        work.finding(
            "The " + " and ".join(f"**{t}**" for t in tied) + " steps tie for the largest "
            "movement within tolerance, so no primary driver is named.",
            items=tuple(movements[t] for t in tied if t in movements),
            kind="driver",
            rank=1,
        )
        return
    if top_name is None or top is None:
        return
    work.finding(
        f"The primary driver is the **{top_name}** step, at {ph(top)}.",
        items=(top,),
        kind="driver",
        rank=1,
        direction=direction(top),
        topic="chain",
    )
    for number, name in ranked(ranking, movements):
        item = movements[name]
        work.finding(
            f"The **{name}** step is also material, at {ph(item)}.",
            items=(item,),
            kind="driver",
            rank=number,
            direction=direction(item),
        )


async def capital_movement(work: Work) -> None:
    opening, closing = work.role("opening"), work.role("closing")
    if opening is None or closing is None:
        work.fail("capital runs missing from scope")
        return
    measures = list(work.task.expected_evidence)
    comparison: ComparisonResult = await work.data(
        "compare_runs", run_a=opening, run_b=closing, measures=measures
    )
    total = row(comparison, "capital.total")
    if total is not None:
        delta = total[2]
        label = phrase(work.label("capital.total"))
        work.finding(
            f"Between the opening and closing capital runs the {label} {movement_phrase(delta)}.",
            items=total,
            kind="movement",
            direction=direction(delta),
        )
    # The aggregates of the modules are not modules (WP17: combined and undiversified too).
    aggregates = (
        "capital.total",
        "capital.diversified",
        "capital.combined",
        "capital.undiversified",
    )
    modules = [key for key in measures if key not in aggregates]
    found = [(key, row(comparison, key)) for key in modules]
    pairs = [(key, r[2]) for key, r in found if r is not None]
    if len(pairs) >= 2:
        names = [work.label(k) for k, _ in pairs]
        movements = dict(zip(names, [d for _, d in pairs], strict=True))
        ranking = await rank(work, list(movements.values()), names)
        top_name, top, tied = top_driver(ranking, movements)
        if top_name is not None and top is not None and not tied:
            work.finding(
                f"The primary driver is the {phrase(top_name)}, at {ph(top)}.",
                items=(top,),
                kind="driver",
                rank=1,
                direction=direction(top),
                topic="capital",
            )
