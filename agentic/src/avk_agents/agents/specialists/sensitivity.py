"""Sensitivity and non-linearity analyst: offline recipes (plan sections 8.3 and 9.3).

- `asym.existing` (rows 1 and 2): official capital is one-sided by construction (N2); products
  with native cases read both directions from an existing Sensitivities run.
- `asym.ladder` (rows 3 and 5): request a shock ladder, then read every measure at every point.
- `asym.counterfactual` (rows 7 and 8): when the asymmetry is confirmed, a one-at-a-time
  counterfactual ladder with the days-based floor switched off (reviewer approval).
"""

from __future__ import annotations

import re

from avk_agents.agents.evidence import analytic_one, scalar
from avk_agents.agents.facts import REPRODUCTION, chain, lineage
from avk_agents.agents.specialists.base import Work
from avk_agents.agents.text import cite
from avk_agents.agents.text import placeholder as ph
from avk_agents.analytics.tolerance import scale_of, within
from avk_agents.schemas.docs import Passage
from avk_agents.schemas.engine import RunSpec, ShockLadderRequest
from avk_agents.schemas.provenance import EvidenceItem
from avk_agents.schemas.tools import AnalyticResult, ComparisonResult, TemplateRef

INTEREST_LADDER = (-0.02, -0.01, -0.005, 0.005, 0.01, 0.02)
FACTOR_LADDER = (0.8, 0.9, 0.95, 1.05, 1.1, 1.2)
COUNTERFACTUAL_INTEREST = (-0.01, 0.01)
COUNTERFACTUAL_FACTORS = (0.9, 1.1)
FLOOR_PARAMETER = "reserve_floor_days"


def ladder_for(shock: str) -> tuple[tuple[float, ...], str]:
    if shock == "interest":
        return INTEREST_LADDER, "additive"
    return FACTOR_LADDER, "multiplicative"


async def base_template(work: Work, base_role: str = "base") -> str | None:
    templates: list[TemplateRef] = await work.engine("list_templates", product=work.product)
    run_id = work.role(base_role)
    for template in templates:
        if template.source_run_id and template.source_run_id == run_id:
            return template.template_id
    valuations = sorted(
        (t for t in templates if t.run_type == "Valuation"), key=lambda t: t.valuation_date
    )
    return valuations[-1].template_id if valuations else None


def _case(cases: list[str], shock: str, up: bool) -> str | None:
    words = {
        "interest": r"interest|rate",
        "lapse": r"lapse",
        "mortality": r"mortality",
        "expense": r"expense",
    }.get(shock, shock)
    marker = r"\bup\b|\+|increase|higher" if up else r"\bdown\b|-|decrease|lower"
    for case in cases:
        lowered = case.lower()
        if re.search(words, lowered) and re.search(marker, lowered):
            return case
    return None


async def asym_existing(work: Work) -> None:
    shock = work.task.inputs.get("shock", "interest")
    headline = work.task.expected_evidence[0]
    capital = work.role("capital")
    semantic = work.run.runtime.semantic
    if capital is not None and shock == "interest":
        keys = [
            k
            for k in ("capital.interest",)
            if k in semantic.measures and semantic.measures[k].applies_to(work.product)
        ]
        if keys:
            items: list[EvidenceItem] = await work.data(
                "get_measure", run_id=capital, measure=keys[0]
            )
            passages: list[Passage] = await work.docs(
                "search_methodology",
                query="stress revaluation per-policy floor maximum",
                scope=["engine", "product"],
                product=work.product,
                k=1,
            )
            item = scalar(items[0]) if items else None
            if item is not None:
                citation = cite(passages[0].passage_id) if passages else ""
                work.finding(
                    f"Official interest capital, {ph(item)}, keeps only the worse shock by "
                    "construction: each policy's stressed revaluation is floored so it is never "
                    "negative and the larger of the up and down results is kept, so the "
                    "direction of the shock is lost "
                    f"{citation}".rstrip()
                    + ".",
                    items=(item,),
                    citations=(passages[0].passage_id,) if passages else (),
                    kind="mechanism",
                    topic="n2",
                )
    sensitivities = work.role("sensitivities")
    if sensitivities is None:
        return
    cases = work.scope.get("cases", {}).get(f"{work.product}:sensitivities", [])
    down, up = _case(cases, shock, up=False), _case(cases, shock, up=True)
    if down is None or up is None:
        work.caveat(
            "The existing sensitivities run has no pair of opposite cases for this shock family."
        )
        return
    values: list[EvidenceItem] = []
    for case in (down, "Base", up):
        found: list[EvidenceItem] = await work.data(
            "get_measure", run_id=sensitivities, measure=headline, case=case
        )
        if not found:
            return
        values.append(found[0])
    ids = [item.evidence_id for item in values]
    directional: AnalyticResult = await work.data(
        "run_analytic", function="sensitivity.directional", evidence_ids=ids, params={}
    )
    ratio: AnalyticResult = await work.data(
        "run_analytic", function="sensitivity.asymmetry_ratio", evidence_ids=ids, params={}
    )
    describe_asymmetry(
        work,
        headline,
        shock,
        analytic_one(directional, stress="down"),
        analytic_one(directional, stress="up"),
        scalar(analytic_one(ratio)),
        source="the existing sensitivities run",
    )


def describe_asymmetry(
    work: Work,
    measure: str,
    shock: str,
    down: EvidenceItem | None,
    up: EvidenceItem | None,
    ratio: EvidenceItem | None,
    *,
    source: str,
) -> None:
    if down is None or up is None or ratio is None or ratio.value is None:
        work.caveat(f"The directional changes could not be derived from {source}.")
        return
    if ratio.value < 1:
        verdict = "so it is less sensitive to the downward shock"
    elif ratio.value > 1:
        verdict = "so it is more sensitive to the downward shock"
    else:
        verdict = "so both directions move it equally"
    label = work.label(measure)
    if label[:2] != label[:2].upper():
        label = label[:1].lower() + label[1:]
    # The ratio and the verdict share a clause of their own, so the audit reads the verdict
    # against the ratio alone (A5: the down-over-up order of the ratio).
    work.finding(
        f"On equal and opposite {shock} shocks in {source}, the {label} moves by {ph(down)} "
        f"for the downward shock and by {ph(up)} for the upward shock; the asymmetry ratio is "
        f"{ph(ratio, 'ratio')}, {verdict}.",
        items=(down, up, ratio),
        kind="asymmetry",
        topic="ladder",
    )
    if ratio.value >= 1:
        work.finding(
            f"For the {label} the downward shock moves it at least as much as the upward shock "
            f"(asymmetry ratio {ph(ratio, 'ratio')}), so a premise of a muted downward response "
            "is not explained for this measure.",
            items=(ratio,),
            kind="caveat",
            topic="premise",
        )


async def asym_ladder(work: Work) -> None:
    shock = work.task.inputs.get("shock", "interest")
    requests = work.my_compute()
    if not requests:
        template = await base_template(work)
        if template is None:
            work.caveat(
                "No registered valuation template was found, so no shock ladder was requested."
            )
            return
        magnitudes, mode = ladder_for(shock)
        request = ShockLadderRequest.model_validate(
            {
                "base": RunSpec.model_validate(
                    {"template_id": template, "run_type": "Valuation", "product": work.product}
                ),
                "risk": shock,
                "magnitudes": magnitudes,
                "mode": mode,
            }
        )
        await work.request_compute(
            "submit_shock_ladder",
            request,
            f"{shock.capitalize()} shock ladder for {work.product}: directional sensitivities",
        )
        return
    done = requests[-1]
    if done.status != "completed":
        work.caveat(
            "The shock ladder was not approved, so the directional analysis uses existing "
            "evidence only."
            if done.status == "rejected"
            else f"The shock ladder did not complete ({done.status})."
        )
        return
    runs = [str(ref["run_id"]) for ref in done.completed_runs]
    base, shocked = runs[0], runs[1:]
    official = _official_closing(work)
    if official is not None:
        # The ladder's unshocked run must reproduce the official valuation (A6, shock ladder);
        # the ladder is materialised from that valuation's template (one lineage, A8).
        headline = work.task.expected_evidence[0]
        check: ComparisonResult = await work.data(
            "compare_runs", run_a=official, run_b=base, measures=[headline]
        )
        parity = next((r.parity for r in check.rows if r.measure == headline), None)
        verdict = REPRODUCTION.get(parity.verdict, "different") if parity else "different"
        if verdict == "different":
            work.caveat(
                "The unshocked ladder run does not reproduce the official valuation within "
                "parity, so the ladder is not used."
            )
            return
        work.fact(chain("shock", runs, {"official_base": official}, [(base, official, verdict)]))
        work.fact(lineage([official, *runs]))
    for run_id in shocked:
        await work.data(
            "compare_runs", run_a=base, run_b=run_id, measures=list(work.task.expected_evidence)
        )


def _official_closing(work: Work) -> str | None:
    return work.role("base") or work.scope.get("run_ids", {}).get(
        f"{work.product}:closing_valuation"
    )


async def asym_counterfactual(work: Work) -> None:
    shock = work.task.inputs.get("shock", "interest")
    headline = work.task.expected_evidence[0]
    ratio = _ratio(list(work.packet["evidence"].values()), headline)
    requests = work.my_compute()
    if not requests:
        if ratio is None or ratio.value is None:
            work.caveat("No asymmetry ratio is available, so no counterfactual was requested.")
            return
        if ratio.value >= 1:
            return  # the analytics task already reported that the premise does not hold
        ladder_requests = [r for task_id in _ladder_tasks(work) for r in work.compute_of(task_id)]
        template = None
        if ladder_requests:
            template = ladder_requests[-1].request.get("base", {}).get("template_id")
        if template is None:
            template = await base_template(work)
        if template is None:
            work.caveat("No valuation template was found for the counterfactual.")
            return
        overrides = {FLOOR_PARAMETER: 0.0}
        magnitudes = COUNTERFACTUAL_INTEREST if shock == "interest" else COUNTERFACTUAL_FACTORS
        request = ShockLadderRequest.model_validate(
            {
                "base": RunSpec.model_validate(
                    {
                        "template_id": template,
                        "run_type": "Valuation",
                        "product": work.product,
                        "parameter_overrides": overrides,
                    }
                ),
                "risk": shock,
                "magnitudes": magnitudes,
                "mode": "additive" if shock == "interest" else "multiplicative",
            }
        )
        await work.request_compute(
            "submit_shock_ladder",
            request,
            f"Counterfactual {shock} ladder for {work.product} with the days-based floor off",
            override_detail={"parameter_overrides": overrides, "template_id": template},
        )
        return
    done = requests[-1]
    if done.status != "completed":
        work.caveat(
            "The counterfactual was not approved, so the floor's share of the asymmetry is not "
            "measured."
            if done.status == "rejected"
            else f"The counterfactual did not complete ({done.status})."
        )
        return
    runs = [str(ref["run_id"]) for ref in done.completed_runs]
    base, minus, plus = runs[0], runs[1], runs[-1]
    official = _official_closing(work)
    if official is not None:
        # Materialised from the same template with one stated parameter override (A8).
        work.fact(lineage([official, *runs]))
    # Reviewer-approved override runs: they reproduce no official run, by design (A6).
    work.fact({"counterfactual_run_ids": runs, "allowed_run_ids": runs})
    values: list[EvidenceItem] = []
    for run_id in (minus, plus):
        comparison: ComparisonResult = await work.data(
            "compare_runs", run_a=base, run_b=run_id, measures=[headline]
        )
        row = next((r for r in comparison.rows if r.measure == headline), None)
        if row is None:
            return
        if not values:
            values.append(row.b)
            values.append(row.a)
        else:
            values.append(row.b)
    counterfactual: AnalyticResult = await work.data(
        "run_analytic",
        function="sensitivity.asymmetry_ratio",
        evidence_ids=[item.evidence_id for item in values],
        params={},
    )
    ratio_without = scalar(analytic_one(counterfactual))
    if ratio_without is None or ratio_without.value is None or ratio is None or ratio.value is None:
        return
    share: AnalyticResult = await work.data(
        "run_analytic",
        function="attribution.delta",
        evidence_ids=[ratio_without.evidence_id, ratio.evidence_id],
        params={},
    )
    floor_share = scalar(analytic_one(share))
    if floor_share is None or floor_share.value is None:
        return
    scale = scale_of((ratio_without.value, ratio.value))
    if within("value", floor_share.value, 0.0, scale, monetary=False):
        statement = (
            "Switching the days-based floor off leaves the asymmetry ratio within parity "
            "tolerance of the original, so the days-based floor parameter does not drive the "
            "asymmetry at the tested shocks."
        )
    else:
        statement = (
            f"With the days-based floor switched off, the asymmetry ratio becomes "
            f"{ph(ratio_without, 'ratio')}; switching only this mechanism, the floor accounts for "
            f"{ph(floor_share, 'ratio')} of the ratio, and its interactions with other mechanisms "
            "are not separated."
        )
    work.finding(
        statement,
        items=(ratio_without, floor_share, ratio),
        kind="mechanism",
        topic="floor",
    )
    work.caveat(
        "The counterfactual overrides a product parameter; the non-negativity floor itself is "
        "code and cannot be switched off without an engine change."
    )


def _ladder_tasks(work: Work) -> list[str]:
    """Tasks of the current attempt that requested this product's (non-counterfactual) ladder."""
    prefix = f"{work.attempt}:"
    return sorted(
        {
            r.task_id
            for key, r in work.packet["compute"].items()
            if key.startswith(prefix)
            and r.tool == "submit_shock_ladder"
            and not r.override
            and r.request.get("base", {}).get("product") == work.product
        }
    )


def _ratio(items: list[EvidenceItem], measure: str) -> EvidenceItem | None:
    """The asymmetry ratio the analytics task derived for the measure."""
    for item in items:
        if item.measure == measure and (item.provenance.function or "").endswith("asymmetry_ratio"):
            return item
    return None
