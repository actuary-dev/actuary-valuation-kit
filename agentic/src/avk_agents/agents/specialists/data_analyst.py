"""Data analyst: offline recipes (plan sections 7, 8.3, 9.2 row 4 and 9.3 row 6).

- `crossbasis.settings`: run settings of the IFRS 17 and capital runs; mechanism X3 (discount
  curves), the risk-adjustment method (X4) and the transition note (X7).
- `asym.analytics`: directional changes, asymmetry ratio, convexity, effective duration, the
  kink location and the floor bite at each side of the ladder, all from `run_analytic`. The
  floors are named as a mechanism (N1) only when they hold back different amounts on the two
  shocks; equal bites under parity are listed as ruled out.
"""

from __future__ import annotations

from avk_agents.agents.evidence import analytic_one, first, scalar
from avk_agents.agents.specialists.base import Work
from avk_agents.agents.specialists.sensitivity import describe_asymmetry
from avk_agents.agents.text import cite
from avk_agents.agents.text import placeholder as ph
from avk_agents.analytics.tolerance import scale_of, within
from avk_agents.schemas.docs import SettingExplanation
from avk_agents.schemas.provenance import EvidenceItem
from avk_agents.schemas.tools import AnalyticResult


def _setting(settings: list[SettingExplanation], *names: str) -> SettingExplanation | None:
    wanted = {name.lower() for name in names}
    for setting in settings:
        if setting.setting.lower() in wanted:
            return setting
    return None


def _cited(setting: SettingExplanation) -> tuple[str, tuple[str, ...]]:
    if setting.passage is None:
        return "", ()
    return " " + cite(setting.passage.passage_id), (setting.passage.passage_id,)


async def crossbasis_settings(work: Work) -> None:
    rollforward, capital = work.role("rollforward"), work.role("closing")
    if rollforward is None or capital is None:
        work.fail("IFRS 17 or capital run missing from scope")
        return
    ifrs: list[SettingExplanation] = await work.docs(
        "get_run_settings_explained", run_id=rollforward
    )
    solvency: list[SettingExplanation] = await work.docs(
        "get_run_settings_explained", run_id=capital
    )
    current = _setting(ifrs, "Current_Curve")
    discount = _setting(solvency, "Discount_Curve")
    if current is not None and discount is not None:
        text, citations = _cited(current)
        if current.value == discount.value:
            work.finding(
                f"Discount curves: both bases discount on the `{current.value}` curve, so a "
                f"curve difference does not explain the divergence{text}.",
                citations=citations,
                kind="mechanism",
                topic="x3",
                ruled_out=True,
            )
        else:
            work.finding(
                f"Discount curves: the IFRS 17 run uses the `{current.value}` current curve "
                f"and the capital run the `{discount.value}` curve, so the bases discount "
                f"differently{text}.",
                citations=citations,
                kind="mechanism",
                topic="x3",
            )
    method = _setting(ifrs, "RA_Method")
    if method is not None:
        text, citations = _cited(method)
        work.finding(
            f"The IFRS 17 risk adjustment uses the `{method.value}` method{text}.",
            citations=citations,
            kind="definition",
            topic="x4",
        )
    for setting in ifrs:
        if "transition" in setting.setting.lower():
            text, citations = _cited(setting)
            work.finding(
                "In-force contracts are recognised at the valuation date, a transition "
                f"simplification recorded with the run{text}.",
                citations=citations,
                kind="caveat",
                topic="x7",
            )
            break


async def asym_analytics(work: Work) -> None:
    ladder_task = work.task.inputs.get("ladder", "")
    shock = work.task.inputs.get("shock", "interest")
    requests = [r for r in work.compute_of(ladder_task) if r.status == "completed"]
    if not requests:
        work.caveat(
            "No completed shock ladder is available, so no directional analytics were "
            "derived from a ladder."
        )
        return
    ladder = requests[-1]
    magnitudes = [float(m) for m in ladder.request.get("magnitudes", [])]
    runs = [str(ref["run_id"]) for ref in ladder.completed_runs]
    if len(runs) != len(magnitudes) + 1:
        work.fail("the ladder's runs do not match its magnitudes")
        return
    base, shocked = runs[0], dict(zip(magnitudes, runs[1:], strict=True))
    evidence = list(work.evidence.values())
    additive = ladder.request.get("mode", "additive") == "additive"
    neutral, preset = (0.0, 0.01) if additive else (1.0, 0.1)
    pairs = [
        (down, up)
        for up in magnitudes
        if up > neutral
        for down in magnitudes
        if down < neutral and abs((up - neutral) + (down - neutral)) < 1e-12
    ]
    if not pairs:
        work.fail("the ladder has no pair of opposite shocks")
        return
    # The pair nearest the preset size (one percentage point, or ten per cent for factors).
    down_shock, up_shock = min(pairs, key=lambda pair: abs(abs(pair[1] - neutral) - preset))
    down_run, up_run = shocked[down_shock], shocked[up_shock]
    h = up_shock - neutral
    for index, measure in enumerate(work.task.expected_evidence):
        v0 = first(evidence, measure=measure, run_id=base)
        v_minus = first(evidence, measure=measure, run_id=down_run)
        v_plus = first(evidence, measure=measure, run_id=up_run)
        if v0 is None or v_minus is None or v_plus is None:
            continue
        ids = [v_minus.evidence_id, v0.evidence_id, v_plus.evidence_id]
        if index == 0:
            await _headline(work, measure, shock, ids, h, base, shocked, evidence, neutral)
    await _floors(work, evidence, down_run, up_run)


async def _headline(
    work: Work,
    measure: str,
    shock: str,
    ids: list[str],
    h: float,
    base: str,
    shocked: dict[float, str],
    evidence: list[EvidenceItem],
    neutral: float,
) -> None:
    directional: AnalyticResult = await work.data(
        "run_analytic", function="sensitivity.directional", evidence_ids=ids, params={}
    )
    ratio: AnalyticResult = await work.data(
        "run_analytic", function="sensitivity.asymmetry_ratio", evidence_ids=ids, params={}
    )
    describe_asymmetry(
        work,
        measure,
        shock,
        analytic_one(directional, stress="down"),
        analytic_one(directional, stress="up"),
        scalar(analytic_one(ratio)),
        source="the ladder",
    )
    convexity: AnalyticResult = await work.data(
        "run_analytic", function="sensitivity.convexity", evidence_ids=ids, params={"h": h}
    )
    duration: AnalyticResult = await work.data(
        "run_analytic",
        function="sensitivity.effective_duration",
        evidence_ids=ids,
        params={"h": h},
    )
    c, d = scalar(analytic_one(convexity)), scalar(analytic_one(duration))
    if c is not None and d is not None:
        work.finding(
            f"Its convexity is {ph(c, 'ratio')} and its effective duration {ph(d)}.",
            items=(c, d),
            kind="asymmetry",
            topic="ladder",
        )
    ladder_points = sorted([(neutral, base), *shocked.items()])
    ladder_items = [first(evidence, measure=measure, run_id=run) for _, run in ladder_points]
    if all(item is not None for item in ladder_items):
        kink: AnalyticResult = await work.data(
            "run_analytic",
            function="sensitivity.kink_locator",
            evidence_ids=[item.evidence_id for item in ladder_items if item is not None],
            params={"shocks": [shock_size for shock_size, _ in ladder_points]},
        )
        where = scalar(analytic_one(kink))
        if where is not None:
            work.finding(
                f"The slope of the ladder changes most at a shock of {ph(where)}, where a "
                "floor or guarantee starts or stops binding.",
                items=(where,),
                kind="asymmetry",
                topic="ladder",
            )


async def _floors(work: Work, evidence: list[EvidenceItem], down_run: str, up_run: str) -> None:
    semantic = work.run.runtime.semantic
    pair = next(
        (
            m.inputs
            for m in semantic.measures.values()
            if m.function == "floors.bite"
            and m.applies_to(work.product)
            and len(m.inputs) == 2
            and m.products != "any"
        ),
        None,
    )
    if pair is None:
        return
    bites: list[EvidenceItem] = []
    for run_id in (down_run, up_run):
        held = first(evidence, measure=pair[0], run_id=run_id)
        unfloored = first(evidence, measure=pair[1], run_id=run_id)
        if held is None or unfloored is None:
            return
        result: AnalyticResult = await work.data(
            "run_analytic",
            function="floors.bite",
            evidence_ids=[held.evidence_id, unfloored.evidence_id],
            params={},
        )
        bite = scalar(analytic_one(result))
        if bite is None:
            return
        bites.append(bite)
    down, up = bites[0].value, bites[1].value
    if (
        down is not None
        and up is not None
        and within("value", down, up, scale_of((down, up)), monetary=True)
    ):
        # The floors hold back the same amount in both directions: they mute the response
        # but do not make it asymmetric (plan 9.3, N1), so the mechanism is ruled out.
        work.finding(
            f"The general-fund floors hold back {ph(bites[0])} under the downward shock and "
            f"{ph(bites[1])} under the upward shock, the same within parity tolerance, so they "
            "do not make the response asymmetric.",
            items=tuple(bites),
            kind="mechanism",
            topic="floor",
            ruled_out=True,
        )
        return
    work.finding(
        f"The general-fund floors hold back {ph(bites[0])} under the downward shock and "
        f"{ph(bites[1])} under the upward shock; a policy held at a floor does not respond to "
        "the shock.",
        items=tuple(bites),
        kind="mechanism",
        topic="floor",
    )
