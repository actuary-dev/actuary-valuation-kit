"""Read-only results explorer projections over catalogue and analytics tools (plan 3, 9, 12)."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal
from typing import Any, Literal, Protocol

from avk_agents.agents.tools import DATA, ENGINE
from avk_agents.schemas.data import Waterfall
from avk_agents.schemas.engine import AocResult, JobStatus, LadderResult
from avk_agents.schemas.provenance import EvidenceItem, Frozen, RunRef
from avk_agents.schemas.tools import AnalyticResult, ComparisonResult, RunDescription
from avk_agents.semantic.registry import Measure, load


class ReadTool(Protocol):
    async def __call__(self, server: str, name: str, **arguments: Any) -> Any: ...


class BasisRow(Frozen):
    basis: str
    measure: str
    label: str
    column: str | None = None
    opening: EvidenceItem | None = None
    closing: EvidenceItem | None = None
    movement: EvidenceItem | None = None
    percentage: EvidenceItem | None = None
    note: str | None = None
    # A book ratio per policy; it is not on the same scale as the totals of the other bases.
    per_policy: bool = False


class BasesView(Frozen):
    product: str
    run_a: str
    run_b: str
    rows: tuple[BasisRow, ...]


class ShockPoint(Frozen):
    case: str
    shock: float | None
    run_id: str
    change: EvidenceItem


class SensitivityPair(Frozen):
    size: float
    up: EvidenceItem
    down: EvidenceItem
    ratio: EvidenceItem | None = None
    convexity: EvidenceItem | None = None
    duration: EvidenceItem | None = None


class SensitivitySeries(Frozen):
    basis: str
    measure: str
    label: str
    column: str | None
    base: EvidenceItem
    points: tuple[ShockPoint, ...]
    pairs: tuple[SensitivityPair, ...]


class Ladder(Frozen):
    id: str
    label: str
    risk: str
    mode: Literal["additive", "multiplicative", "categorical"]
    series: tuple[SensitivitySeries, ...]


class LaddersView(Frozen):
    product: str
    ladders: tuple[Ladder, ...]


class MovementStep(Frozen):
    name: str
    evidence: EvidenceItem
    column: str | None = None


class MovementBridge(Frozen):
    basis: str
    measure: str
    label: str
    steps: tuple[MovementStep, ...]
    residual: EvidenceItem | None
    closes: bool | None


class MovementView(Frozen):
    product: str
    run_a: str
    run_b: str
    bridges: tuple[MovementBridge, ...]


BASIS_LABELS = {
    "reserving": "Statutory / reserving",
    "be": "Best estimate",
    "mc": "Market-consistent",
}
HEADLINES = {
    "UNIT_LINKED": ("ul.total_reserve", "ul.be_reserve", "ul.mc_bel"),
    "DEFERRED_ANNUITY": ("deferred_annuity.reserve", "deferred_annuity.be_reserve"),
    "IMMEDIATE_ANNUITY": ("immediate_annuity.reserve", "immediate_annuity.be_reserve"),
    "PARTICIPATING": (
        "participating.reserve",
        "participating.be_reserve",
        "participating.mc_bel",
    ),
}
PROTECTION_HEADLINES = ("protection.net_reserve_pp", "protection.be_reserve")
REPORTING = (
    ("IFRS 17", "ifrs.bel_current", "Best-estimate liability", "IFRS17"),
    ("IFRS 17", "ifrs.ra_current", "Risk adjustment", "IFRS17"),
    ("IFRS 17", "ifrs.csm_bridge", "Contractual service margin", "IFRS17"),
    (
        "Solvency II",
        "sii.technical_provisions",
        "Illustrative technical provisions",
        "TechnicalProvisions",
    ),
    ("Solvency II", "capital.risk_margin_proxy", "Risk margin proxy", "StressCapital"),
    ("Solvency II", "capital.total", "Capital requirement", "StressCapital"),
)
PROVISIONS_DETAIL = (
    "sii.gross_best_estimate",
    "sii.reinsurance_recoverables",
    "sii.risk_margin",
    "sii.net_technical_provisions",
)
LADDER_JOB = re.compile(r"\[shock_ladder (job_[0-9a-f]+): ([^\]]+)\]$")
AOC_JOB = re.compile(r"\[aoc (job_[0-9a-f]+): [^\]]+\]$")


def is_valuation(run: RunRef) -> bool:
    """A completed valuation, excluding intermediate chains and ladder points (plan 9)."""
    return (
        run.status == "completed"
        and run.run_type == "Valuation"
        and not (
            run.parent_run_ids or LADDER_JOB.search(run.purpose) or AOC_JOB.search(run.purpose)
        )
    )


def _measure_groups(product: str) -> dict[str, list[Measure]]:
    groups: dict[str, list[Measure]] = {basis: [] for basis in BASIS_LABELS}
    for measure in load().measures.values():
        if (
            measure.basis in groups
            and measure.applies_to(product)
            and "Valuation" in measure.run_types
            and measure.unit == "currency"
        ):
            groups[measure.basis].append(measure)
    preferred = HEADLINES.get(product, PROTECTION_HEADLINES)
    for measures in groups.values():
        measures.sort(key=lambda m: (m.key not in preferred, m.kind != "column"))
    return groups


def _by_date(runs: Sequence[RunRef], anchor: RunRef, run_type: str) -> RunRef | None:
    if anchor.run_type == run_type:
        return anchor
    matches = [
        run
        for run in runs
        if run.run_type == run_type and run.valuation_date == anchor.valuation_date
    ]
    exact = [r for r in matches if anchor.template_id and r.template_id == anchor.template_id]
    if exact:
        return exact[0] if len(exact) == 1 else None
    # A different registered template is a different book. Older workspaces may omit templates.
    legacy = [r for r in matches if not (anchor.template_id and r.template_id)]
    return legacy[0] if len(legacy) == 1 else None


class Explorer:
    """Compose catalogue results and immutable evidence, without requesting a projection."""

    def __init__(self, read: ReadTool) -> None:
        self.read = read

    async def inactive_job(self, job_id: str) -> bool:
        status: JobStatus | None = await self.read(ENGINE, "get_job", job_id=job_id)
        return status is not None and status.state != "completed"

    async def runs(self, product: str) -> list[RunRef]:
        runs: list[RunRef] = await self.read(
            DATA, "list_runs", product=product, kind="engine_run", limit=500
        )
        return [r for r in runs if r.status == "completed" and r.products == (product,)]

    async def measure(self, run: RunRef, key: str, case: str = "Base") -> EvidenceItem | None:
        result: list[EvidenceItem] | None = await self.read(
            DATA, "get_measure", run_id=run.run_id, measure=key, case=case
        )
        return result[0] if result and len(result) == 1 and result[0].shape == "scalar" else None

    async def analytic(
        self, function: str, items: Sequence[EvidenceItem], **params: Any
    ) -> tuple[EvidenceItem, ...]:
        if any(item.value is None for item in items):
            return ()
        result: AnalyticResult | None = await self.read(
            DATA,
            "run_analytic",
            function=function,
            evidence_ids=[item.evidence_id for item in items],
            params=params,
        )
        return result.evidence if result else ()

    async def scalar(
        self, function: str, items: Sequence[EvidenceItem], **params: Any
    ) -> EvidenceItem | None:
        return next(iter(await self.analytic(function, items, **params)), None)

    async def rollforward(self, run: RunRef, balance: str) -> Waterfall | None:
        result: Waterfall | None = await self.read(
            DATA, "get_rollforward", run_id=run.run_id, balance=balance, group_by=[]
        )
        return result

    async def opening_matches(self, a: RunRef, ifrs: RunRef) -> bool:
        """Confirm the reporting interval in the stored IFRS 17 settings (plan 9.2)."""
        info: RunDescription | None = await self.read(DATA, "describe_run", run_id=ifrs.run_id)
        if not info:
            return False
        opening: Any = info.settings
        for key in ("IFRS17", "Roll_Forward", "Opening", "Valuation_Date"):
            if not isinstance(opening, dict):
                return False
            opening = opening.get(key)
        return isinstance(opening, str) and opening == a.valuation_date.isoformat()

    async def basis_row(
        self,
        product: str,
        basis: str,
        key: str,
        label: str,
        a: RunRef | None,
        b: RunRef | None,
        valuation_open: RunRef | None = None,
    ) -> BasisRow:
        definition = load().measures.get(key)
        row = BasisRow(
            basis=basis,
            measure=key,
            label=label,
            column=definition.column if definition else None,
            per_policy=definition is not None and definition.aggregation == "book_ratio",
        )
        if definition is None or not definition.applies_to(product):
            return row.model_copy(update={"note": "Unavailable in the measure registry"})
        first = last = change = percentage = None
        note: str | None = None
        if a and b and definition.kind != "bridge":
            comparison: ComparisonResult | None = await self.read(
                DATA, "compare_runs", run_a=a.run_id, run_b=b.run_id, measures=[key]
            )
            if comparison and len(comparison.rows) == 1:
                result = comparison.rows[0]
                first, last, change = result.a, result.b, result.delta
                if any(x is not None and x.shape != "scalar" for x in (first, last, change)):
                    # A by-step measure compares as a series; a grid cell holds one figure.
                    return row.model_copy(
                        update={"note": "A series by projection step, not a single figure"}
                    )
                if not comparison.comparable:
                    note = (
                        "; ".join(comparison.comparability_notes) or "Run comparability unverified"
                    )
        if definition.kind == "bridge" and definition.balance:
            opening = await self.rollforward(a, definition.balance) if a else None
            closing = await self.rollforward(b, definition.balance) if b else None
            first = opening.steps[-1] if opening and opening.steps else None
            last = closing.steps[-1] if closing and closing.steps else None
            if first is None and b and closing and closing.steps and valuation_open:
                if await self.opening_matches(valuation_open, b):
                    first = closing.steps[0]
                    note = "Opening CSM from the closing run’s roll-forward"
        else:
            if first is None and a:
                first = await self.measure(a, key)
            if last is None and b:
                last = await self.measure(b, key)
        if first is not None and last is not None:
            if change is None:
                change = await self.scalar("attribution.delta", [first, last])
            percentage = await self.scalar("attribution.pct_change", [first, last])
        return row.model_copy(
            update={
                "opening": first,
                "closing": last,
                "movement": change,
                "percentage": percentage,
                "note": note
                or ("No evidence for one or both valuations" if not first or not last else None),
            }
        )

    async def bases(self, product: str, runs: list[RunRef], a: RunRef, b: RunRef) -> BasesView:
        rows: list[BasisRow] = []
        for basis, definitions in _measure_groups(product).items():
            if not definitions:
                rows.append(
                    BasisRow(
                        basis=BASIS_LABELS[basis],
                        measure=basis,
                        label="Headline reserve",
                        note="Unavailable in the measure registry",
                    )
                )
            for definition in definitions:
                rows.append(
                    await self.basis_row(
                        product, BASIS_LABELS[basis], definition.key, definition.label, a, b
                    )
                )
        for basis, key, label, kind in REPORTING:
            rows.append(
                await self.basis_row(
                    product, basis, key, label, _by_date(runs, a, kind), _by_date(runs, b, kind), a
                )
            )
        for key in PROVISIONS_DETAIL:
            definition = load().measure(key)
            if definition.applies_to(product):
                rows.append(
                    await self.basis_row(
                        product,
                        "Solvency II",
                        key,
                        definition.label,
                        _by_date(runs, a, "TechnicalProvisions"),
                        _by_date(runs, b, "TechnicalProvisions"),
                    )
                )
        return BasesView(product=product, run_a=a.run_id, run_b=b.run_id, rows=tuple(rows))

    async def series(
        self,
        product: str,
        base: RunRef,
        points: Sequence[tuple[RunRef, str, float | None]],
        *,
        interest: bool,
    ) -> tuple[SensitivitySeries, ...]:
        series: list[SensitivitySeries] = []
        for basis, definitions in _measure_groups(product).items():
            for definition in definitions:
                baseline = await self.measure(base, definition.key)
                if baseline is None or baseline.value is None:
                    continue
                changes: list[ShockPoint] = []
                signed: dict[float, tuple[EvidenceItem, EvidenceItem]] = {}
                for run, case, shock in points:
                    item = await self.measure(run, definition.key, case)
                    change = (
                        await self.scalar("attribution.delta", [baseline, item]) if item else None
                    )
                    if item is None or change is None or change.value is None:
                        continue
                    changes.append(
                        ShockPoint(case=case, shock=shock, run_id=run.run_id, change=change)
                    )
                    if shock is not None and shock != 0:
                        signed[shock] = (item, change)
                if not changes:
                    continue
                pairs = []
                for shock in sorted(s for s in signed if s > 0 and -s in signed):
                    down, up = signed[-shock], signed[shock]
                    inputs = [down[0], baseline, up[0]]
                    pairs.append(
                        SensitivityPair(
                            size=shock,
                            up=up[1],
                            down=down[1],
                            ratio=await self.scalar("sensitivity.asymmetry_ratio", inputs),
                            convexity=await self.scalar("sensitivity.convexity", inputs, h=shock),
                            duration=await self.scalar(
                                "sensitivity.effective_duration", inputs, h=shock
                            )
                            if interest
                            else None,
                        )
                    )
                series.append(
                    SensitivitySeries(
                        basis=BASIS_LABELS[basis],
                        measure=definition.key,
                        label=definition.label,
                        column=definition.column,
                        base=baseline,
                        points=tuple(changes),
                        pairs=tuple(pairs),
                    )
                )
        return tuple(series)

    async def ladders(self, product: str) -> LaddersView:
        runs = await self.runs(product)
        known = {run.run_id: run for run in runs}
        jobs: dict[str, list[tuple[RunRef, str]]] = defaultdict(list)
        for run in runs:
            if match := LADDER_JOB.search(run.purpose):
                jobs[match[1]].append((run, match[2]))
        ladders = []
        used: set[str] = set()
        for job, entries in jobs.items():
            if await self.inactive_job(job):
                used.update(run.run_id for run, _label in entries)
                continue
            raw = await self.read(ENGINE, "get_ladder_result", job_id=job)
            result = LadderResult.model_validate(raw) if raw is not None else None
            if result and result.product == product:
                base = next(
                    (p for p in result.points if p.case == "Base" and p.magnitude == 0), None
                )
                if not base or any(p.run_id not in known for p in result.points):
                    continue
                points = [
                    (
                        known[p.run_id],
                        p.case,
                        p.magnitude
                        if result.mode == "additive"
                        else float(Decimal(str(p.magnitude)) - 1),
                    )
                    for p in result.points
                    if p != base
                ]
                series = await self.series(
                    product, known[base.run_id], points, interest=result.risk == "interest"
                )
                if series:
                    ladders.append(
                        Ladder(
                            id=job,
                            risk=result.risk,
                            mode=result.mode,
                            label=entries[0][0].purpose.split(" [shock_ladder")[0],
                            series=series,
                        )
                    )
                    used.update(p.run_id for p in result.points)
                continue

            # The data catalogue can be visible to a caller who cannot see the job manifest.
            # Read its entitled outcomes, but only present the printed labels for the shocks.
            for run, label in entries:
                if run.run_type != "Valuation" or len(run.parent_run_ids) != 1:
                    continue
                parent = known.get(run.parent_run_ids[0])
                if not parent:
                    continue
                series = await self.series(product, parent, [(run, "Base", None)], interest=False)
                if series:
                    ladders.append(
                        Ladder(
                            id=run.run_id,
                            label=run.purpose,
                            risk=label.strip().partition(" ")[0] or "Scenario",
                            mode="categorical",
                            series=series,
                        )
                    )
        for run in runs:
            if run.run_id in used or "Base" not in run.cases or run.run_type != "Sensitivities":
                continue
            # Older official runs provide case names without a structured shock magnitude.
            for case in (case for case in run.cases if case != "Base"):
                series = await self.series(product, run, [(run, case, None)], interest=False)
                if series:
                    ladders.append(
                        Ladder(
                            id=f"{run.run_id}:{case}",
                            label=run.purpose,
                            risk=case,
                            mode="categorical",
                            series=series,
                        )
                    )
        return LaddersView(product=product, ladders=tuple(ladders))

    async def bridge(
        self, basis: str, definition: Measure, names: Sequence[str], items: Sequence[EvidenceItem]
    ) -> MovementBridge:
        checks = await self.analytic("waterfall.check_rollforward", items)
        residual = next((e for e in checks if e.label.endswith(".residual")), None)
        return MovementBridge(
            basis=basis,
            measure=definition.key,
            label=definition.label,
            steps=tuple(
                MovementStep(name=n, evidence=e, column=c)
                for n, e, c in zip(names, items, definition.columns(), strict=True)
            ),
            residual=residual,
            closes=None,
        )

    async def movement(
        self, product: str, runs: list[RunRef], a: RunRef, b: RunRef
    ) -> MovementView:
        bridges = []
        known = {r.run_id: r for r in runs}
        jobs = dict.fromkeys(m[1] for r in runs if (m := AOC_JOB.search(r.purpose)))
        recent: list[JobStatus] | None = await self.read(ENGINE, "list_jobs", limit=500)
        for status in recent or ():
            ids = {ref.run_id for ref in status.completed_runs}
            if status.state == "completed" and {a.run_id, b.run_id} <= ids:
                jobs[status.job_id] = None
        for job in jobs:
            if await self.inactive_job(job):
                continue
            result: AocResult | None = await self.read(ENGINE, "get_aoc_result", job_id=job)
            if (
                not result
                or (result.official_opening_run_id, result.official_closing_run_id)
                != (a.run_id, b.run_id)
                or len(result.steps) < 2
                or any(s.run_id not in known for s in result.steps)
                or (
                    not result.reproduced
                    and (result.steps[0].run_id, result.steps[-1].run_id) != (a.run_id, b.run_id)
                )
            ):
                continue
            for basis, definitions in _measure_groups(product).items():
                for definition in definitions[:1]:
                    levels = []
                    for step in result.steps:
                        value = await self.measure(known[step.run_id], definition.key, step.case)
                        if value is not None and value.value is not None:
                            levels.append(value)
                    if len(levels) != len(result.steps):
                        continue
                    names = [step.name for step in result.steps]
                    analytic = await self.analytic("attribution.sequential", levels, labels=names)
                    derived = {e.filters.get("step"): e for e in analytic}
                    if not all(name in derived for name in names[1:]):
                        continue
                    residual = derived.get("Unexplained")
                    steps = [
                        ("Opening", levels[0]),
                        *((n, derived[n]) for n in names[1:]),
                        ("Closing", levels[-1]),
                    ]
                    bridges.append(
                        MovementBridge(
                            basis=BASIS_LABELS[basis],
                            measure=definition.key,
                            label=definition.label,
                            steps=tuple(
                                MovementStep(name=name, evidence=item, column=definition.column)
                                for name, item in steps
                            ),
                            residual=residual,
                            closes=residual.filters.get("telescopes") == "true"
                            if residual
                            else None,
                        )
                    )
            break
        if (ifrs := _by_date(runs, b, "IFRS17")) and await self.opening_matches(a, ifrs):
            for definition in load().measures.values():
                if definition.kind != "bridge" or not definition.balance:
                    continue
                waterfall = await self.rollforward(ifrs, definition.balance)
                if waterfall and len(waterfall.steps) == len(definition.steps):
                    bridge = await self.bridge(
                        "IFRS 17", definition, definition.steps, waterfall.steps
                    )
                    bridges.append(bridge.model_copy(update={"closes": waterfall.closes}))
        return MovementView(product=product, run_a=a.run_id, run_b=b.run_id, bridges=tuple(bridges))
