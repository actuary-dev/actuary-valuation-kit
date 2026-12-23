"""An invented demo book served in process: the offline stand-in for the three servers.

Plan sections 9 and 14 and interfaces.md sections 4 and 5. `DemoWorld` answers every tool the
offline recipes call for the three walkthroughs on an invented UNIT_LINKED book (and invented
capital, IFRS 17 and ladder runs), with the result shapes of interfaces.md section 4. Every
derived number comes from the registered analytics through `analytics.evidence.derive`, with
its parents and arguments recorded, so the audit gate can recompute it (A4); every source item
carries a query, its digest and the digests of the files it reads, so it can be refetched (A3).

`WorldGateway` serves the world through the `ToolGateway` protocol and records each call with
its result. The recordings are the walkthrough fixtures (`agents/fixtures/*.json`) that
`FakeGateway` replays; `record_fixture` writes them and a test checks they are current.

The figures are invented. Nothing here reads a real book, a run store or the engine.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from avk_agents.analytics import ANALYTICS
from avk_agents.analytics.evidence import derive
from avk_agents.analytics.sensitivity import EFFECTIVE_DURATION_UNIT
from avk_agents.analytics.tolerance import scale_of, within
from avk_agents.schemas.data import Waterfall
from avk_agents.schemas.decisions import RunStanding
from avk_agents.schemas.docs import (
    FormulaDependency,
    FormulaLineage,
    Passage,
    SettingExplanation,
)
from avk_agents.schemas.engine import (
    AocRequest,
    AocResult,
    CapabilityMatrix,
    CostEstimate,
    JobStatus,
    JobTicket,
    RunSpec,
    ShockLadderRequest,
    StepRun,
)
from avk_agents.schemas.plan import ApprovalRecord
from avk_agents.schemas.provenance import (
    EvidenceItem,
    InputDigest,
    Provenance,
    RunRef,
    SavedRunRef,
    canonical_json,
    result_sha256,
    seal,
    sha256_hex,
    unsealed_id,
)
from avk_agents.schemas.tools import (
    AnalyticResult,
    AttributionResult,
    ComparisonResult,
    ComparisonRow,
    Contribution,
    ParityVerdict,
    TemplateRef,
    ToolError,
)
from avk_agents.semantic.registry import SemanticLayer, capabilities
from avk_agents.semantic.registry import load as load_semantic

DATA, ENGINE, DOCS = "actuarial-data", "valuation-engine", "methodology-docs"
PRODUCT = "UNIT_LINKED"
AT = datetime(2026, 1, 15, 9, 0, tzinfo=UTC)
OPENING_DATE, CLOSING_DATE = date(2024, 12, 31), date(2025, 12, 31)
VERSION = "1.0.0"


def digest(text: str, length: int = 64) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


BUILD = digest("demo world engine build")
COMMIT = digest("demo world engine commit", 40)
KERNELS = {PRODUCT: digest("demo world kernel UNIT_LINKED")}

# Invented valuation pairs for read-only questions (plan sections 9 and 14).
OTHER_VALUATIONS: dict[str, dict[str, tuple[float, float]]] = {
    "TERM": {
        "protection.net_reserve_pp": (320, 362),
        "protection.gross_reserve_pp": (350, 398),
        "protection.be_reserve": (3_200_000, 3_572_000),
    },
    "CREDIT_LIFE": {"protection.be_reserve": (18_000_000, 20_100_000)},
    "CRITICAL_ILLNESS_RIDER": {"protection.be_reserve": (10_800_000, 10_000_000)},
    "PARTICIPATING": {
        "participating.reserve": (25_000_000, 25_500_000),
        "participating.unfloored_reserve": (24_800_000, 25_150_000),
        "participating.reserve_floor_adjustment": (200_000, 350_000),
    },
    "IMMEDIATE_ANNUITY": {"immediate_annuity.reserve": (11_000_000, 11_200_000)},
}

# Invented aggregate values. The identities of the semantic layer hold exactly: the total
# reserve is the unit plus the non-unit reserve, and the non-unit reserve is the general-fund
# reserve held plus the revival provision (the world sums them below, as the engine does).
VALUATION_LEAVES: dict[str, dict[str, float]] = {
    "opening": {
        "ul.unit_reserve": 841_235_000.0,
        "ul.gf_reserve_dcf": 12_480_000.0,
        "ul.gf_reserve_floor": 9_150_000.0,
        "ul.gf_reserve_held": 14_960_000.0,
        "ul.revival_provision": 1_240_000.0,
        "ul.be_reserve": 838_400_000.0,
        "ul.mc_bel": 829_750_000.0,
        "ul.mc_gf_bel": -11_485_000.0,
        "ul.vif": 61_300_000.0,
        "ul.pvfp": 68_900_000.0,
        "ul.sum_at_risk": 2_315_000_000.0,
        "ul.total_reserve_pp": 85_743.5,
    },
    "closing": {
        "ul.unit_reserve": 905_118_000.0,
        "ul.gf_reserve_dcf": 11_020_000.0,
        "ul.gf_reserve_floor": 9_870_000.0,
        "ul.gf_reserve_held": 15_430_000.0,
        "ul.revival_provision": 1_310_000.0,
        "ul.be_reserve": 901_200_000.0,
        "ul.mc_bel": 893_640_000.0,
        "ul.mc_gf_bel": -11_478_000.0,
        "ul.vif": 66_150_000.0,
        "ul.pvfp": 73_400_000.0,
        "ul.sum_at_risk": 2_402_000_000.0,
        "ul.total_reserve_pp": 92_185.8,
    },
}
# Capital by module (WP17). Total = combined + operational risk, as the engine writes it; the
# combined capital equals the diversified capital (no diversification floor). Diversification
# is combined less the six modules: 24,850,000 - 37,100,000 = -12,250,000 at the opening and
# 27,700,000 - 40,200,000 = -12,500,000 at the closing.
CAPITAL_VALUES: dict[str, dict[str, float]] = {
    "opening": {
        "capital.mortality": 1_200_000.0,
        "capital.lapse": 6_000_000.0,
        "capital.expense": 1_500_000.0,
        "capital.life_catastrophe": 800_000.0,
        "capital.interest": 6_200_000.0,
        "capital.equity": 21_400_000.0,
        "capital.operational_risk": 3_100_000.0,
        "capital.diversified": 24_850_000.0,
        "capital.combined": 24_850_000.0,
        "capital.total": 27_950_000.0,
        "capital.risk_margin_proxy": 9_600_000.0,
    },
    "closing": {
        "capital.mortality": 1_250_000.0,
        "capital.lapse": 5_600_000.0,
        "capital.expense": 1_550_000.0,
        "capital.life_catastrophe": 800_000.0,
        "capital.interest": 6_900_000.0,
        "capital.equity": 24_100_000.0,
        "capital.operational_risk": 3_300_000.0,
        "capital.diversified": 27_700_000.0,
        "capital.combined": 27_700_000.0,
        "capital.total": 31_000_000.0,
        "capital.risk_margin_proxy": 10_400_000.0,
    },
}
IFRS_STEPS: tuple[tuple[str, float], ...] = (
    ("opening", 118_000_000.0),
    ("new_business", 7_800_000.0),
    ("interest", 2_950_000.0),
    ("experience", -1_450_000.0),
    ("assumptions", 3_900_000.0),
    ("release", -13_600_000.0),
)
IFRS_VALUES = {"ifrs.bel_current": 884_200_000.0, "ifrs.ra_current": 17_300_000.0}
# Chained AoC: the total reserve after each step switches to closing inputs. The first and the
# last runs reproduce the official opening and closing runs; the economic step moves most.
CHAIN_MOVES = (9_000_000.0, 48_000_000.0, -3_500_000.0)
# Attribution by dimension: (key, status, policies, share of the movement).
ATTRIBUTION: dict[str, tuple[tuple[str, str, int, float], ...]] = {
    "variant_id": (
        ("ul_growth", "stayer", 4_210, 0.58),
        ("ul_classic", "stayer", 3_380, 0.27),
        ("ul_classic", "new", 640, 0.09),
        ("other", "exit", 37, 0.04),
        ("ul_growth", "exit", 7, 0.02),
    ),
    "portfolio": (
        ("retail", "stayer", 6_770, 0.71),
        ("corporate", "stayer", 640, 0.15),
        ("retail", "new", 610, 0.12),
        ("direct", "stayer", 30, 0.002),
        ("workplace", "stayer", 30, 0.002),
        ("affinity", "stayer", 30, 0.002),
        ("advised", "stayer", 30, 0.002),
        ("regional", "stayer", 30, 0.002),
        ("partner", "stayer", 30, 0.002),
        ("branch", "exit", 44, 0.002),
        ("mutual", "new", 10, 0.002),
        ("broker", "new", 10, 0.002),
        ("association", "new", 10, 0.002),
    ),
}
TOP_UP = 0.02  # top-up and maturity outgo per unit of the unit reserve, invented
FLOOR_SWITCH_OFF = "gf_reserve_floor_days"


def run_id(name: str) -> str:
    return "run_" + digest(f"demo world run {name}", 16)


@dataclass(frozen=True)
class WorldRun:
    name: str
    ref: RunRef
    kind: str  # valuation, capital, ifrs, chain, ladder
    values: Mapping[str, float]


def _ref(
    name: str,
    run_type: str,
    valuation_date: date,
    *,
    product: str = PRODUCT,
    parents: Sequence[str] = (),
    cases: Sequence[str] = ("Base",),
    purpose: str = "Invented demo world run",
) -> RunRef:
    rid = run_id(name)
    return RunRef.model_validate(
        {
            "run_id": rid,
            "run_type": run_type,
            "products": (product,),
            "valuation_date": valuation_date,
            "status": "completed",
            "engine_version": "demo",
            "engine_build": BUILD,
            "engine_commit": COMMIT,
            "kernel_identities": {product: digest(f"demo world kernel {product}")},
            "spec_sha256": digest(f"spec {name}"),
            "config_sha256": digest(f"config {name}"),
            "assumption_set_id": "ul-demo@1" if product == PRODUCT else f"{product.lower()}-demo@1",
            "inputs": (InputDigest(logical_name=None, path=f"{rid}/run.json", sha256=digest(rid)),),
            "cases": tuple(cases),
            "stresses": (),
            "purpose": purpose,
            "parent_run_ids": tuple(parents),
            "created_at": AT,
        }
    )


def valuation_values(leaves: Mapping[str, float]) -> dict[str, float]:
    values = dict(leaves)
    values["ul.non_unit_reserve"] = values["ul.gf_reserve_held"] + values["ul.revival_provision"]
    values["ul.total_reserve"] = values["ul.unit_reserve"] + values["ul.non_unit_reserve"]
    values["ul.maturity_top_up_outgo_active"] = values["ul.unit_reserve"] * TOP_UP
    values["ul.dpf_guarantee_outgo"] = values["ul.gf_reserve_floor"] * TOP_UP
    return values


def ladder_values(
    base: Mapping[str, float],
    shock: float,
    *,
    floor: bool = True,
    curvature: float | None = None,
) -> dict[str, float]:
    """An invented convex response to an additive rate shock: falling rates raise liabilities
    more than rising rates lower them, and the days-based floor binds once rates rise (a kink).
    Switching the floor off (`floor=False`) is the counterfactual of plan 9.3; `curvature`
    replaces the liabilities' quadratic coefficient for a counterfactual template variant."""
    leaves = {key: base[key] for key in VALUATION_LEAVES["closing"]}
    # Liabilities respond less to falling rates than to rising ones while the floors bind
    # (concave); with the floor switched off the response is nearly symmetric.
    if curvature is None:
        curvature = 45.0 if floor else 10.0
    factor = 1 - 2.5 * shock - curvature * shock * shock
    for key in ("ul.unit_reserve", "ul.be_reserve", "ul.mc_bel"):
        leaves[key] = base[key] * factor
    dcf = base["ul.gf_reserve_dcf"] * (1 - 9.0 * shock + 140.0 * shock * shock)
    floor_level = base["ul.gf_reserve_floor"] if floor else 0.0
    excess = base["ul.gf_reserve_held"] - max(
        base["ul.gf_reserve_dcf"], base["ul.gf_reserve_floor"]
    )
    leaves["ul.gf_reserve_dcf"] = dcf
    leaves["ul.gf_reserve_held"] = max(dcf, floor_level) + excess
    return valuation_values(leaves)


def passage_id(doc_id: str, anchor: str, commit: str | None, text: str) -> str:
    return "ps_" + sha256_hex(canonical_json([doc_id, anchor, commit, text]))[:12]


TOPIC_DOCS: tuple[tuple[tuple[str, ...], str, str, str], ...] = (
    # (query words, document, heading, text). Invented summaries of the methodology.
    (
        ("floor", "general-fund", "days"),
        "docs/products/unit-linked/reserves.md",
        "General-fund reserve floors",
        "The general-fund reserve held is the larger of the discounted non-unit reserve, zero "
        "and the days-based floor, applied policy by policy before aggregation.",
    ),
    (
        ("unit reserve", "unit", "fund"),
        "docs/products/unit-linked/reserves.md",
        "Unit reserve",
        "The unit reserve is the value of units allocated to the policy at the valuation date, "
        "so it follows fund values and unit prices.",
    ),
    (
        ("total reserve", "reserve", "identity"),
        "docs/products/unit-linked/reserves.md",
        "Total reserve",
        "The total reserve is the unit reserve plus the non-unit reserve, and the non-unit "
        "reserve is the general-fund reserve held plus the revival provision.",
    ),
    (
        ("chain", "analysis of change", "aoc", "step"),
        "docs/engine/analysis-of-change.md",
        "Chained analysis of change",
        "Each step switches one input group from the opening to the closing basis and "
        "revalues; the step movement is the change in the measure at that step.",
    ),
    (
        ("capital", "aggregation", "diversif"),
        "docs/engine/capital.md",
        "Capital aggregation",
        "Module capital is aggregated with the correlation matrix and operational risk is "
        "added after diversification.",
    ),
    (
        ("csm", "roll-forward", "ifrs", "release"),
        "docs/engine/ifrs17.md",
        "CSM roll-forward",
        "The contractual service margin is rolled forward for new business, interest "
        "accretion, experience and assumption changes, then released by coverage units.",
    ),
    (
        ("stress", "interest", "maximum", "per-policy", "shock", "asymmetr", "convex"),
        "docs/engine/stress-capital.md",
        "Interest-rate stress",
        "Interest-rate capital is the per-policy maximum of the up and down stress losses, "
        "floored at zero, so the official figure is one-sided.",
    ),
    (
        ("curve", "discount", "risk adjustment", "basis"),
        "docs/engine/bases.md",
        "Discount curves by basis",
        "IFRS 17 measurement uses the current curve while Solvency II uses the regulatory "
        "discount curve, so the two bases discount the same cash flows differently.",
    ),
)


def _match_topic(query: str) -> tuple[str, str, str, str]:
    lowered = query.lower()
    best = max(
        TOPIC_DOCS, key=lambda topic: sum(word in lowered for word in topic[0]), default=None
    )
    assert best is not None
    _, doc, heading, text = best
    anchor = heading.lower().replace(" ", "-")
    return doc, anchor, heading, text


@dataclass
class Job:
    job_id: str
    tool: str
    runs: tuple[RunRef, ...]
    polls: int = 0
    step_names: tuple[str, ...] = ()  # a chained AoC: "Opening" then each step
    templates: tuple[str, str] = ("", "")  # a chained AoC: opening and closing template ids


@dataclass
class DemoWorld:
    """The invented book: runs, templates, documents, the evidence cache and the job queue."""

    semantic: SemanticLayer = field(default_factory=load_semantic)
    polls_to_complete: int = 2
    runs: dict[str, WorldRun] = field(default_factory=dict)
    cache: dict[str, EvidenceItem] = field(default_factory=dict)
    jobs: dict[str, Job] = field(default_factory=dict)
    approvals: dict[str, str] = field(default_factory=dict)
    pending: dict[str, WorldRun] = field(default_factory=dict)  # runs of submitted jobs
    passages: dict[str, Passage] = field(default_factory=dict)
    # Counterfactual variants of the closing template (plan 9.3, row 8): mechanism id -> the
    # liabilities' quadratic coefficient with that mechanism switched off (45 leaves it as is).
    variants: Mapping[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for side, when in (("opening", OPENING_DATE), ("closing", CLOSING_DATE)):
            self._add(
                f"valuation-{side}",
                _ref(f"valuation-{side}", "Valuation", when),
                "valuation",
                valuation_values(VALUATION_LEAVES[side]),
            )
            self._add(
                f"capital-{side}",
                _ref(f"capital-{side}", "StressCapital", when),
                "capital",
                CAPITAL_VALUES[side],
            )
        self._add(
            "ifrs-closing",
            _ref("ifrs-closing", "IFRS17", CLOSING_DATE),
            "ifrs",
            {**IFRS_VALUES, **{f"ifrs.step.{name}": value for name, value in IFRS_STEPS}},
        )
        for product, measures in OTHER_VALUATIONS.items():
            for index, (side, when) in enumerate(
                (("opening", OPENING_DATE), ("closing", CLOSING_DATE))
            ):
                name = f"{product.lower()}-valuation-{side}"
                self._add(
                    name,
                    _ref(name, "Valuation", when, product=product),
                    "valuation",
                    {key: float(amounts[index]) for key, amounts in measures.items()},
                )

    def _add(self, name: str, ref: RunRef, kind: str, values: Mapping[str, float]) -> WorldRun:
        world_run = WorldRun(name, ref, kind, dict(values))
        self.runs[ref.run_id] = world_run
        return world_run

    def official(self, name: str) -> str:
        return run_id(name)

    # Evidence ---------------------------------------------------------------------------

    def _keep(self, item: EvidenceItem) -> EvidenceItem:
        self.cache[item.evidence_id] = item
        return item

    def source_item(
        self,
        world_run: WorldRun,
        measure: str,
        value: float,
        *,
        tool: str = "get_measure",
        label: str | None = None,
        filters: Mapping[str, str] | None = None,
        sign: str | None = None,
        step: int | None = None,
    ) -> EvidenceItem:
        known = self.semantic.measures.get(measure)
        rid = world_run.ref.run_id
        (product,) = world_run.ref.products
        table = f"{product}_Base_aggregate_output"
        if world_run.kind == "capital":
            table = f"{product}_StressCapital_aggregate_output"
        elif world_run.kind == "ifrs":
            table = "IFRS17_rollforward"
        column = known.column if known and known.column else measure.rsplit(".", 1)[-1]
        where = " AND ".join(f"{key} = '{val}'" for key, val in sorted((filters or {}).items()))
        sql = f'SELECT sum("{column}") FROM "{rid}"."{table}"' + (
            f" WHERE {where}" if where else ""
        )
        path = f"{rid}/{table}.csv"
        resolved_step = (
            step
            if step is not None
            else (known.step if known and isinstance(known.step, int) else None)
        )
        item = EvidenceItem(
            evidence_id=unsealed_id(),
            label=label or (known.label if known else measure),
            measure=measure,
            basis=known.basis if known else "none",
            step=resolved_step,
            filters={"product": product, "case": "Base", **dict(filters or {})},
            unit=known.unit if known else "currency",
            sign_convention=sign or (known.sign if known else "signed_movement"),
            shape="scalar",
            value=value,
            provenance=Provenance(
                run_ids=(rid,),
                source_files=(InputDigest(logical_name=None, path=path, sha256=digest(path)),),
                query_sql=sql,
                query_sha256=sha256_hex(sql.encode("utf-8")),
                tool=f"{DATA}/{tool}@{VERSION}",
                computed_at=AT,
                result_sha256=result_sha256(value=value),
            ),
        )
        return self._keep(seal(item))

    def derived(
        self,
        name: str,
        arguments: Mapping[str, Any],
        *,
        label: str,
        unit: str,
        sign: str,
        select: str | Callable[[Any], float | None] | None = None,
        filters: Mapping[str, str] | None = None,
        measure: str | None = None,
        step: int | None = None,
    ) -> tuple[EvidenceItem, Any]:
        """A registered analytic with its parents and exact arguments recorded (interfaces 4.1).

        An item derived from inputs of one measure keeps that measure, so a later task finds
        the asymmetry ratio or the delta of the measure it asked about.
        """
        inputs = [
            value
            for argument in arguments.values()
            for value in _flatten(argument)
            if isinstance(value, EvidenceItem)
        ]
        shared = {item.measure for item in inputs}
        if measure is None and len(shared) == 1:
            measure = shared.pop()
        item, raw = derive(
            name,
            arguments,
            label=label,
            unit=unit,  # type: ignore[arg-type]
            sign_convention=sign,
            select=select,
            filters=filters,
            measure=measure,
            step=step,
            computed_at=AT,
        )
        parents = tuple(
            dict.fromkeys(
                value.evidence_id
                for argument in arguments.values()
                for value in _flatten(argument)
                if isinstance(value, EvidenceItem)
            )
        )
        described = {key: _describe(arguments[key]) for key in sorted(arguments)}
        sealed = seal(
            item.model_copy(
                update={
                    "provenance": item.provenance.model_copy(
                        update={
                            "parents": parents,
                            "arguments": described,
                            "arguments_sha256": sha256_hex(canonical_json(described)),
                        }
                    )
                }
            )
        )
        return self._keep(sealed), raw

    # actuarial-data ---------------------------------------------------------------------

    def list_runs(
        self,
        product: str | None = None,
        run_type: str | None = None,
        kind: str | None = None,
        limit: int = 50,
        **_: Any,
    ) -> list[RunRef | SavedRunRef]:
        """The unscoped graph walkthroughs use the flagship unit-linked book.

        The other invented books are available by product and in the explorer's catalogue.
        """
        if kind == "saved_reference":
            return []
        if product is None and kind is None and run_type is not None:
            product = PRODUCT
        found: list[RunRef | SavedRunRef] = [
            r.ref
            for r in self.runs.values()
            if r.kind in ("valuation", "capital", "ifrs")
            and (product is None or product in r.ref.products)
            and (run_type is None or r.ref.run_type == run_type)
        ]
        return found[:limit]

    def get_run(self, run_id: str) -> RunRef | ToolError:
        found = self.runs.get(run_id)
        if found is None:
            return ToolError(code="not_found", message="unknown run", tool=f"{ENGINE}/get_run")
        return found.ref

    def get_run_standing(self, run_ids: list[str]) -> dict[str, RunStanding]:
        official = {
            template.source_run_id
            for product in {p for run in self.runs.values() for p in run.ref.products}
            for template in self.list_templates(product)
        }
        research = {run.run_id for job in self.jobs.values() for run in job.runs}
        return {
            key: RunStanding(
                standing="official"
                if key in official
                else "research"
                if key in research
                else "unrecorded"
            )
            for key in run_ids
            if key in self.runs
        }

    def _value(self, world_run: WorldRun, measure: str) -> float | None:
        return world_run.values.get(measure)

    def get_measure(
        self,
        run_id: str,
        measure: str,
        group_by: Sequence[str] = (),
        filters: Mapping[str, str] | None = None,
        case: str = "Base",
        scenario: str | None = None,
        step: int | None = None,
    ) -> list[EvidenceItem] | ToolError:
        del group_by, scenario
        world_run = self.runs.get(run_id)
        if world_run is None:
            return ToolError(code="not_found", message="unknown run", tool=f"{DATA}/get_measure")
        value = self._value(world_run, measure)
        if value is None or case != "Base" or filters:
            return []
        return [self.source_item(world_run, measure, value, step=step)]

    def compare_runs(
        self, run_a: str, run_b: str, measures: Sequence[str], group_by: Sequence[str] = ()
    ) -> ComparisonResult | ToolError:
        del group_by
        a_run, b_run = self.runs.get(run_a), self.runs.get(run_b)
        if a_run is None or b_run is None:
            return ToolError(code="not_found", message="unknown run", tool=f"{DATA}/compare_runs")
        rows: list[ComparisonRow] = []
        for measure in measures:
            va, vb = self._value(a_run, measure), self._value(b_run, measure)
            if va is None or vb is None:
                continue
            a = self.source_item(a_run, measure, va)
            b = self.source_item(b_run, measure, vb)
            label = a.label[:1].upper() + a.label[1:]
            delta, _ = self.derived(
                "attribution.delta",
                {"a": a, "b": b},
                label=f"{label}, change",
                unit=a.unit,
                sign="signed_movement",
                measure=measure,
                step=a.step,
            )
            scale = scale_of((va, vb))
            identical = va == vb
            close = within("value", vb, va, scale, monetary=a.unit == "currency")
            verdict = "identical" if identical else ("within_tolerance" if close else "different")
            rows.append(
                ComparisonRow(
                    measure=measure,
                    a=a,
                    b=b,
                    delta=delta,
                    parity=ParityVerdict(
                        verdict=verdict,
                        tolerance_class="value",
                        max_abs_diff=abs(vb - va),
                        allowed=0.0,
                    ),
                )
            )
        comparable = (
            a_run.ref.engine_build == b_run.ref.engine_build
            and a_run.ref.kernel_identities == b_run.ref.kernel_identities
            and a_run.ref.run_type == b_run.ref.run_type
        )
        return ComparisonResult(run_a=run_a, run_b=run_b, comparable=comparable, rows=tuple(rows))

    def attribute_movement(
        self,
        run_a: str,
        run_b: str,
        measure: str,
        dimension: str,
        top_n: int = 10,
        min_cell: int = 10,
    ) -> AttributionResult | ToolError:
        from math import fsum

        from avk_agents.analytics.identities import check_sum

        if top_n < 1 or min_cell < 10:
            return ToolError(code="guardrail", message="Invalid display limit or cell size")
        a_run, b_run = self.runs.get(run_a), self.runs.get(run_b)
        cells = ATTRIBUTION.get(dimension)
        if a_run is None or b_run is None or cells is None:
            return ToolError(code="invalid_argument", message="unknown run or dimension")
        if a_run.ref.products != (PRODUCT,) or b_run.ref.products != (PRODUCT,):
            return ToolError(code="not_found", message="no seriatim attribution for this demo pair")
        va, vb = self._value(a_run, measure), self._value(b_run, measure)
        if va is None or vb is None:
            return ToolError(code="not_found", message="measure not on both runs")
        movement = vb - va
        total = self.source_item(
            b_run,
            measure,
            movement,
            tool="attribute_movement",
            label="Movement attributed",
            sign="signed_movement",
        )
        amounts = [
            (key, status, policies, round(movement * share, 2))
            for key, status, policies, share in cells
        ]
        closure = check_sum(movement, [row[3] for row in amounts])
        public = [row for row in amounts if row[0] != "other" and row[2] >= min_cell]
        hidden = [row for row in amounts if row[0] == "other" or row[2] < min_cell]
        hidden_policies = sum(row[2] for row in hidden)
        if hidden and hidden_policies < min_cell and public:
            merge = min(public, key=lambda row: (row[2], row[0], row[1]))
            public.remove(merge)
            hidden.append(merge)
            hidden_policies += merge[2]
        suppressed = fsum(row[3] for row in hidden) if hidden else None
        if hidden_policies >= min_cell:
            assert suppressed is not None
            public.append(("other", "all", hidden_policies, suppressed))
        ordered = sorted(public, key=lambda row: (-abs(row[3]), row[0], row[1]))
        contributions: list[Contribution] = []
        for rank, (key, status, policies, amount) in enumerate(ordered[:top_n], start=1):
            if key == "other":
                suppressed = None
            item = self.source_item(
                b_run,
                measure,
                amount,
                tool="attribute_movement",
                label=f"Movement from {status} policies in {key}",
                filters={dimension: key, "status": status},
                sign="signed_movement",
            )
            contributions.append(
                Contribution(
                    key=key,
                    status=status,
                    policies=policies,
                    contribution=item,
                    rank=rank,
                )
            )

        def subtotal(label: str, amount: float, output: str) -> EvidenceItem:
            item = self.source_item(
                b_run,
                measure,
                amount,
                tool="attribute_movement",
                label=label,
                sign="signed_movement",
            )
            arguments = {
                "run_a": run_a,
                "run_b": run_b,
                "measure": measure,
                "dimension": dimension,
                "top_n": top_n,
                "min_cell": min_cell,
                "output": output,
            }
            provenance = item.provenance.model_copy(
                update={
                    "arguments": arguments,
                    "arguments_sha256": sha256_hex(canonical_json(arguments)),
                }
            )
            return self._keep(seal(item.model_copy(update={"provenance": provenance})))

        omitted = [row for row in ordered[top_n:] if row[0] != "other"]
        return AttributionResult(
            run_a=run_a,
            run_b=run_b,
            measure=measure,
            dimension=dimension,
            total=total,
            seriatim_reconciles=True,
            contributions=tuple(contributions),
            unexplained=subtotal("Unresolved movement", closure.residual, "unexplained"),
            other_attributable=(
                subtotal(
                    "Other attributable movement",
                    fsum(row[3] for row in omitted),
                    "other_attributable",
                )
                if omitted
                else None
            ),
            other_groups=len(omitted),
            other_policies=sum(row[2] for row in omitted),
            suppressed=(
                subtotal("Suppressed movement", suppressed, "suppressed")
                if suppressed is not None
                else None
            ),
            suppressed_policies=(
                hidden_policies if suppressed is not None and hidden_policies >= min_cell else None
            ),
            closes=closure.holds,
        )

    def get_rollforward(
        self, run_id: str, balance: str, group_by: Sequence[str] = ("Product",)
    ) -> Waterfall | ToolError:
        world_run = self.runs.get(run_id)
        if world_run is None or world_run.kind != "ifrs" or balance != "csm":
            return ToolError(code="not_found", message="no roll-forward for this run and balance")
        steps: list[EvidenceItem] = []
        balance_value = 0.0
        for name, value in IFRS_STEPS:
            balance_value = value if name == "opening" else balance_value + value
            sign = (
                "csm_balance"
                if name == "opening"
                else ("negative_movement" if name == "release" else "signed_movement")
            )
            steps.append(
                self.source_item(
                    world_run,
                    "ifrs.csm_bridge",
                    value,
                    tool="get_rollforward",
                    label=f"CSM {name.replace('_', ' ')}"
                    + ("" if name == "opening" else " movement"),
                    filters={"step": name},
                    sign=sign,
                )
            )
        steps.append(
            self.source_item(
                world_run,
                "ifrs.csm_bridge",
                balance_value,
                tool="get_rollforward",
                label="CSM closing",
                filters={"step": "closing"},
                sign="csm_balance",
            )
        )
        return Waterfall.model_validate(
            {
                "run_id": run_id,
                "measure": "ifrs.csm_bridge",
                "balance": balance,
                "group_by": tuple(group_by),
                "steps": tuple(steps),
                "groups": (),
                "closes": True,
                "max_residual": 0.0,
                "rows": 12,
                "max_row_residual": 0.0,
                "release_sign": "negative_movement",
                "release_sign_holds": True,
                "release_sign_violations": 0,
            }
        )

    def get_evidence(self, evidence_id: str) -> EvidenceItem | ToolError:
        item = self.cache.get(evidence_id)
        if item is None:
            return ToolError(code="not_found", message="evidence not in the cache")
        return item

    def run_analytic(
        self, function: str, evidence_ids: Sequence[str], params: Mapping[str, Any] | None = None
    ) -> AnalyticResult | ToolError:
        params = dict(params or {})
        if function not in ANALYTICS:
            return ToolError(code="invalid_argument", message=f"unknown analytic {function}")
        missing = [key for key in evidence_ids if key not in self.cache]
        if missing:
            return ToolError(code="not_found", message="evidence not in the cache")
        items = [self.cache[key] for key in evidence_ids]
        try:
            out = ANALYTIC_ADAPTERS[function](self, items, params)
        except (KeyError, ValueError, IndexError, TypeError) as exc:
            return ToolError(code="invalid_argument", message=f"{function}: {type(exc).__name__}")
        return AnalyticResult(function=function, evidence=tuple(out), parents=tuple(evidence_ids))

    # valuation-engine -------------------------------------------------------------------

    def list_templates(self, product: str) -> list[TemplateRef]:
        if product != PRODUCT:
            return []
        out = []
        for name in ("valuation-opening", "valuation-closing"):
            world_run = self.runs[run_id(name)]
            out.append(
                TemplateRef(
                    template_id=f"ul-{name}@v",
                    run_type="Valuation",
                    products=(PRODUCT,),
                    valuation_date=world_run.ref.valuation_date,
                    assumption_set_id="ul-demo@1",
                    run_file_sha256=digest(f"template {name}"),
                    input_digests={"policy_data": digest(f"policies {name}")},
                    source_run_id=world_run.ref.run_id,
                    description="Invented demo template",
                )
            )
        for mechanism in sorted(self.variants):
            out.append(
                TemplateRef(
                    template_id=self.variant_template(mechanism),
                    run_type="Valuation",
                    products=(PRODUCT,),
                    valuation_date=CLOSING_DATE,
                    assumption_set_id="ul-demo@1",
                    run_file_sha256=digest(f"template variant {mechanism}"),
                    input_digests={"policy_data": digest("policies valuation-closing")},
                    source_run_id=None,
                    description=f"Invented counterfactual variant without {mechanism}",
                    counterfactual_of="ul-valuation-closing@v",
                    switches_off=mechanism,
                )
            )
        return out

    @staticmethod
    def variant_template(mechanism: str) -> str:
        return f"ul-valuation-closing-cf-{mechanism.lower()}@v"

    def _estimate(self, compute_class: str) -> CostEstimate:
        return CostEstimate.model_validate(
            {
                "compute_class": compute_class,
                "projections": 5,
                "policy_months": 1_200_000,
                "estimated_seconds": 40.0 if compute_class == "standard" else 400.0,
                "cold_compile_risk": False,
                "requires_approval_by": "reviewer" if compute_class == "heavy" else "requester",
                "basis": "invented demo coefficients",
            }
        )

    def _submit(
        self,
        tool: str,
        payload: Mapping[str, Any],
        approval_token: str | None,
        runs: Sequence[RunRef],
        compute_class: str,
    ) -> JobTicket:
        key = digest(canonical_json({"tool": tool, "request": dict(payload)}).decode(), 12)
        job_id = f"job_{key}"
        estimate = self._estimate(compute_class)
        if not approval_token:
            return JobTicket(
                job_id=job_id,
                run_ids=(),
                state="awaiting_approval",
                deduplicated=False,
                estimate=estimate,
            )
        job = self.jobs.get(job_id)
        if job is None:
            for ref in runs:
                self.runs.setdefault(ref.run_id, self.pending[ref.run_id])
            job = self.jobs[job_id] = Job(job_id, tool, tuple(runs))
        return JobTicket(
            job_id=job_id,
            run_ids=tuple(r.run_id for r in job.runs),
            state="queued",
            deduplicated=False,
            estimate=estimate,
        )

    def submit_aoc(
        self, request: Mapping[str, Any], purpose: str, approval_token: str | None = None
    ) -> JobTicket:
        del purpose
        aoc = AocRequest.model_validate(request)
        opening = valuation_values(VALUATION_LEAVES["opening"])
        closing = valuation_values(VALUATION_LEAVES["closing"])
        names = ["Opening"] + [step.name for step in aoc.steps]
        refs: list[RunRef] = []
        total = opening["ul.total_reserve"]
        for index, name in enumerate(names):
            if index == len(names) - 1:
                values = closing
            elif index == 0:
                values = opening
            else:
                # Each intermediate run moves every measure by the same share of its full
                # movement as the total reserve has moved so far; the total itself is exact.
                total += CHAIN_MOVES[(index - 1) % len(CHAIN_MOVES)]
                share = (total - opening["ul.total_reserve"]) / (
                    closing["ul.total_reserve"] - opening["ul.total_reserve"]
                )
                values = {
                    key: opening[key] + share * (closing[key] - opening[key])
                    for key in opening
                    if key in closing
                }
                values["ul.total_reserve"] = total
            label = f"aoc-{index}-{name}"
            ref = _ref(
                label, "Valuation", CLOSING_DATE, purpose=f"Chained analysis of change: {name}"
            )
            self.pending[ref.run_id] = WorldRun(label, ref, "chain", values)
            refs.append(ref)
        ticket = self._submit("submit_aoc", request, approval_token, refs, "standard")
        if ticket.job_id in self.jobs:
            job = self.jobs[ticket.job_id]
            job.step_names = tuple(names)
            job.templates = (aoc.opening_template_id, aoc.closing_template_id)
        return ticket

    def get_aoc_result(self, job_id: str) -> AocResult | ToolError:
        """The chain in step order (the real server's `get_aoc_result`); the graph reads its
        reproduction from `compare_runs`, so the world reports only the steps."""
        job = self.jobs.get(job_id)
        if job is None or not job.step_names:
            return ToolError(code="not_found", message="no completed AoC job with this id")
        return AocResult(
            job_id=job_id,
            product=PRODUCT,
            mechanism="chained_valuations",
            opening_template_id=job.templates[0],
            closing_template_id=job.templates[1],
            official_opening_run_id=self.official("valuation-opening"),
            official_closing_run_id=self.official("valuation-closing"),
            steps=tuple(
                StepRun(index=index, name=name, run_id=ref.run_id)
                for index, (name, ref) in enumerate(zip(job.step_names, job.runs, strict=True))
            ),
            measures=(),
            reproduction=(),
            reproduced=False,
            notes=("invented demo world: steps only",),
        )

    def submit_shock_ladder(
        self, request: Mapping[str, Any], purpose: str, approval_token: str | None = None
    ) -> JobTicket:
        del purpose
        ladder = ShockLadderRequest.model_validate(request)
        base = valuation_values(VALUATION_LEAVES["closing"])
        shocks = ((0.0,) if ladder.include_base else ()) + tuple(ladder.magnitudes)
        floor = not any("floor" in key for key in ladder.base.parameter_overrides)
        variant = next(
            (m for m in self.variants if self.variant_template(m) == ladder.base.template_id),
            None,
        )
        curvature = None if variant is None else self.variants[variant]
        suffix = ("" if floor else "-nofloor") + ("" if variant is None else f"-cf-{variant}")
        refs: list[RunRef] = []
        for shock in shocks:
            label = f"ladder-{ladder.risk}-{shock:+.4f}{suffix}"
            # As the engine plans a ladder, each shocked point is a child of the base point.
            ref = _ref(
                label,
                "Valuation",
                CLOSING_DATE,
                parents=(refs[0].run_id,) if refs else (),
                purpose=f"Shock ladder point {shock:+.4f}",
            )
            if curvature is None:
                values = ladder_values(base, shock, floor=floor)
            else:
                values = ladder_values(base, shock, floor=floor, curvature=curvature)
            self.pending[ref.run_id] = WorldRun(label, ref, "ladder", values)
            refs.append(ref)
        compute = "standard" if floor else "heavy"
        return self._submit("submit_shock_ladder", request, approval_token, refs, compute)

    def submit_run(
        self, spec: Mapping[str, Any], purpose: str, approval_token: str | None = None
    ) -> JobTicket:
        del purpose
        run_spec = RunSpec.model_validate(spec)
        base = valuation_values(VALUATION_LEAVES["closing"])
        floor = FLOOR_SWITCH_OFF not in run_spec.parameter_overrides
        shock = 0.0
        for case in run_spec.cases:
            for spec_shock in case.shocks:
                shock = float(getattr(spec_shock, "magnitude", 0.0) or 0.0)
        label = f"run-{digest(canonical_json(dict(spec)).decode(), 8)}"
        ref = _ref(label, run_spec.run_type, CLOSING_DATE, purpose="Counterfactual run")
        self.pending[ref.run_id] = WorldRun(
            label, ref, "ladder", ladder_values(base, shock, floor=floor)
        )
        heavy = "heavy" if run_spec.parameter_overrides else "standard"
        return self._submit("submit_run", spec, approval_token, [ref], heavy)

    def submit_cohort_rerun(
        self, spec: Mapping[str, Any], purpose: str, approval_token: str | None = None
    ) -> JobTicket:
        return self.submit_run(spec, purpose, approval_token)

    def issue_approval(
        self,
        spec_sha256: str,
        decision: str,
        note: str | None = None,
        requester: str | None = None,
        designate_official: bool = False,
    ) -> ApprovalRecord:
        token = None
        if decision == "approve":
            token = "tok_" + digest(f"approval {spec_sha256}", 24)
            self.approvals[spec_sha256] = token
        return ApprovalRecord(
            interrupt="approve_compute",
            decision="approve" if decision == "approve" else "reject",
            decided_by="demo-reviewer",
            role="reviewer",
            decided_at=AT,
            spec_sha256=spec_sha256,
            approval_token=token,
            note=note,
            requester=requester,
        )

    def wait_job(self, job_id: str, timeout_s: int = 20) -> JobStatus | ToolError:
        del timeout_s
        job = self.jobs.get(job_id)
        if job is None:
            return ToolError(code="not_found", message="unknown job")
        job.polls += 1
        if job.polls < self.polls_to_complete:
            return JobStatus(
                job_id=job_id,
                state="projecting",
                stage="projecting",
                elapsed_seconds=20.0 * job.polls,
            )
        return JobStatus(
            job_id=job_id,
            state="completed",
            stage="ingested",
            completed_runs=job.runs,
            elapsed_seconds=20.0 * job.polls,
        )

    def get_job(self, job_id: str) -> JobStatus | ToolError:
        return self.wait_job(job_id)

    # methodology-docs -------------------------------------------------------------------

    def _passage(self, query: str, scope: Sequence[str], product: str | None) -> Passage:
        doc, anchor, heading, text = _match_topic(query)
        regulation = "regulation" in scope and not ({"engine", "product"} & set(scope))
        if regulation:
            doc, anchor = "regulation:demo-summary", anchor
            commit = None
        else:
            commit = COMMIT
        doc_type = "regulation" if regulation else ("product" if "/products/" in doc else "engine")
        return Passage.model_validate(
            {
                "passage_id": passage_id(doc, anchor, commit, text),
                "doc_id": doc,
                "path": doc,
                "anchor": anchor,
                "commit": commit,
                "heading": heading,
                "text": text,
                "doc_type": doc_type,
                "product": product if doc_type == "product" else None,
                "score": 0.0,
            }
        )

    def search_methodology(
        self,
        query: str,
        scope: Sequence[str] = ("engine", "product"),
        product: str | None = None,
        commit: str | None = None,
        k: int = 8,
    ) -> list[Passage]:
        del commit
        found = self._passage(query, scope, product)
        self.passages[found.passage_id] = found
        return [found][:k]

    def get_passage(self, passage_id: str) -> Passage | ToolError:
        found = self.passages.get(passage_id)
        if found is None:
            return ToolError(code="not_found", message="unknown passage")
        return found

    def explain_formula(
        self, product: str, column: str, basis: str | None = None, depth: int = 2
    ) -> FormulaLineage | ToolError:
        del depth
        if product != PRODUCT:
            return ToolError(code="not_found", message="no lineage for this product")
        names = {
            "gf_reserve_dcf": "General fund reserve before floors",
            "gf_reserve_floor": "General fund reserve floor",
            "unit_reserve": "Unit reserve",
            "revival_provision": "Revival provision",
        }
        return FormulaLineage(
            product=product,
            column=column,
            label="General fund reserve held",
            basis=basis,
            expression="max(gf_reserve_dcf, gf_reserve_floor)",
            docstring="Invented demo lineage",
            dependencies=tuple(
                FormulaDependency(name=name, label=label, kind="column", depth=1)
                for name, label in names.items()
            ),
            tables=("mortality",),
            parameters=("reserve_floor_days",),
            run_parameters=("Valuation_Date",),
            kernel_identity=KERNELS[PRODUCT][:16],
            source="avk.api.compile(explain=True)",
        )

    def get_run_settings_explained(self, run_id: str) -> list[SettingExplanation] | ToolError:
        world_run = self.runs.get(run_id)
        if world_run is None:
            return ToolError(code="not_found", message="unknown run")
        curves = self.search_methodology("discount curve by basis", ["engine"], PRODUCT)[0]
        if world_run.kind == "ifrs":
            risk = self.search_methodology("risk adjustment basis", ["engine"], PRODUCT)[0]
            return [
                SettingExplanation(
                    setting="Current_Curve",
                    value="demo_current_curve",
                    explanation="The IFRS 17 current curve with an illiquidity premium.",
                    passage=curves,
                ),
                SettingExplanation(
                    setting="RA_Method",
                    value="cost_of_capital",
                    explanation="Risk adjustment.",
                    passage=risk,
                ),
            ]
        return [
            SettingExplanation(
                setting="Discount_Curve",
                value="demo_regulatory_curve",
                explanation="The regulatory risk-free curve without volatility adjustment.",
                passage=curves,
            )
        ]

    def get_regulatory_reference(self, regime: str, citation: str) -> ToolError:
        del regime, citation
        return ToolError(code="not_found", message="the licensed corpus is not configured")

    def get_governance_record(self, subject: str, as_of: str | None = None) -> list[Any]:
        del subject, as_of
        return []

    def describe_capabilities(self) -> CapabilityMatrix:
        return capabilities()


def _flatten(argument: Any) -> list[Any]:
    if isinstance(argument, (list, tuple)):
        return [value for part in argument for value in _flatten(part)]
    if isinstance(argument, Mapping):
        return [value for part in argument.values() for value in _flatten(part)]
    return [argument]


def _describe(argument: Any) -> Any:
    if isinstance(argument, EvidenceItem):
        return {"evidence_id": argument.evidence_id}
    if isinstance(argument, (list, tuple)):
        return [_describe(a) for a in argument]
    if isinstance(argument, Mapping):
        return {str(key): _describe(value) for key, value in argument.items()}
    return argument


# run_analytic adapters: evidence in, evidence out (the convention of interfaces.md 5.1) ------

Adapter = Callable[[DemoWorld, list[EvidenceItem], dict[str, Any]], list[EvidenceItem]]


def _field(collection: str, index: int, name: str) -> Callable[[Any], float | None]:
    """Select `result.<collection>[index].<name>` from an analytic's result."""

    def pick(result: Any) -> float | None:
        value = getattr(getattr(result, collection)[index], name)
        return None if value is None else float(value)

    return pick


def _value_of(argument: Any) -> Any:
    if isinstance(argument, EvidenceItem):
        return argument.value
    if isinstance(argument, (list, tuple)):
        return [_value_of(part) for part in argument]
    if isinstance(argument, Mapping):
        return {key: _value_of(part) for key, part in argument.items()}
    return argument


def raw_result(name: str, arguments: Mapping[str, Any]) -> Any:
    """The analytic's full result, to read its flags before labelling the items it yields."""
    return ANALYTICS[name].function(**{key: _value_of(v) for key, v in arguments.items()})


def _delta(
    world: DemoWorld, items: list[EvidenceItem], params: dict[str, Any]
) -> list[EvidenceItem]:
    a, b = items
    item, _ = world.derived(
        "attribution.delta",
        {"a": a, "b": b},
        label=f"Change from {_phrase(a.label)} to {_phrase(b.label)}",
        unit=a.unit,
        sign="signed_movement",
    )
    return [item]


def _pct(world: DemoWorld, items: list[EvidenceItem], params: dict[str, Any]) -> list[EvidenceItem]:
    a, b = items
    item, _ = world.derived(
        "attribution.pct_change",
        {"a": a, "b": b},
        label=f"Relative change in {_phrase(b.label)}",
        unit="percent_points",
        sign="signed_movement",
    )
    return [item]


def _check_sum(
    world: DemoWorld, items: list[EvidenceItem], params: dict[str, Any]
) -> list[EvidenceItem]:
    total, *components = items
    raw = raw_result("identities.check_sum", {"total": total, "components": components})
    item, _ = world.derived(
        "identities.check_sum",
        {"total": total, "components": components},
        label=f"Residual of the identity for {_phrase(total.label)}",
        unit=total.unit,
        sign="signed_movement",
        select="residual",
        filters={"component": "residual", "holds": "true" if raw.holds else "false"},
    )
    return [item]


def _rank(
    world: DemoWorld, items: list[EvidenceItem], params: dict[str, Any]
) -> list[EvidenceItem]:
    names = list(params.get("labels") or params.get("names") or [item.label for item in items])
    materiality = float(params.get("materiality", 0.05))
    movements = list(zip(names, items, strict=True))
    ranking = raw_result(
        "attribution.rank_drivers", {"movements": movements, "materiality": materiality}
    )
    out: list[EvidenceItem] = []
    for index, driver in enumerate(ranking.drivers):
        flags = {
            "driver": driver.name,
            "rank": str(driver.rank),
            "material": "true" if driver.material else "false",
            "tied": "true" if driver.name in ranking.tied else "false",
            "primary": "true" if ranking.primary == driver.name else "false",
        }
        item, _ = world.derived(
            "attribution.rank_drivers",
            {"movements": movements, "materiality": materiality},
            label=f"{driver.name} movement in the ranking",
            unit=items[0].unit,
            sign="signed_movement",
            select=_field("drivers", index, "value"),
            filters=flags,
        )
        out.append(item)
        share, _ = world.derived(
            "attribution.rank_drivers",
            {"movements": movements, "materiality": materiality},
            label=f"Share of the gross movement in {driver.name}",
            unit="fraction",
            sign="book_ratio",
            select=_field("drivers", index, "share"),
            filters={"driver": driver.name, "component": "share"},
        )
        out.append(share)
    return out


def _sequential(
    world: DemoWorld, items: list[EvidenceItem], params: dict[str, Any]
) -> list[EvidenceItem]:
    labels = params.get("labels")
    names = list(labels[1:] if labels else params.get("names") or [])
    values = [("Opening", items[0]), *zip(names, items[1:], strict=True)]
    raw = raw_result("attribution.sequential", {"values_by_step": values})
    out: list[EvidenceItem] = []
    for index, movement in enumerate(raw.movements):
        item, _ = world.derived(
            "attribution.sequential",
            {"values_by_step": values},
            label=f"{movement.name} step movement",
            unit=items[0].unit,
            sign="signed_movement",
            select=_field("movements", index, "value"),
            filters={"step": movement.name},
        )
        out.append(item)
    total, _ = world.derived(
        "attribution.sequential",
        {"values_by_step": values},
        label="Total movement across the chain",
        unit=items[0].unit,
        sign="signed_movement",
        select="total",
        filters={"step": "Total"},
    )
    residual, _ = world.derived(
        "attribution.sequential",
        {"values_by_step": values},
        label="Unexplained residual of the chain",
        unit=items[0].unit,
        sign="signed_movement",
        select="residual",
        filters={"step": "Unexplained", "telescopes": "true" if raw.telescopes else "false"},
    )
    return [*out, total, residual]


def _book_ratio(
    world: DemoWorld, items: list[EvidenceItem], params: dict[str, Any]
) -> list[EvidenceItem]:
    count = int(params.get("numerators", 1))
    numerators, denominators = items[:count], items[count:]
    item, _ = world.derived(
        "ratios.book_ratio",
        {"numerators": numerators, "denominators": denominators},
        label=f"Share of {_phrase(denominators[0].label)} in {_phrase(numerators[0].label)}",
        unit="fraction",
        sign="book_ratio",
    )
    return [item]


def _bite(
    world: DemoWorld, items: list[EvidenceItem], params: dict[str, Any]
) -> list[EvidenceItem]:
    held, unfloored = items
    item, _ = world.derived(
        "floors.bite",
        {"held": [held], "unfloored": [unfloored]},
        label=f"Reserve held back by the floors ({_phrase(held.label)})",
        unit=held.unit,
        sign="floor_bite",
        select="bite",
        measure="ul.gf_reserve_floor_bite" if (held.measure or "").startswith("ul.") else None,
        step=held.step,
    )
    return [item]


def _directional(
    world: DemoWorld, items: list[EvidenceItem], params: dict[str, Any]
) -> list[EvidenceItem]:
    v_minus, v0, v_plus = items
    out = []
    for name in ("down", "up"):
        item, _ = world.derived(
            "sensitivity.directional",
            {"v_minus": v_minus, "v0": v0, "v_plus": v_plus},
            label=f"Change in {_phrase(v0.label)} under the {name} shock",
            unit=v0.unit,
            sign="signed_movement",
            select=name,
            filters={"stress": name},
        )
        out.append(item)
    return out


def _scalar_analytic(name: str, label: str, unit: str, sign: str) -> Adapter:
    def adapter(
        world: DemoWorld, items: list[EvidenceItem], params: dict[str, Any]
    ) -> list[EvidenceItem]:
        v_minus, v0, v_plus = items
        arguments: dict[str, Any] = {"v_minus": v_minus, "v0": v0, "v_plus": v_plus}
        if "h" in params:
            arguments["h"] = float(params["h"])
        item, _ = world.derived(
            name, arguments, label=f"{label} of {_phrase(v0.label)}", unit=unit, sign=sign
        )
        return [item]

    return adapter


def _kink(
    world: DemoWorld, items: list[EvidenceItem], params: dict[str, Any]
) -> list[EvidenceItem]:
    shocks = [float(s) for s in params["shocks"]]
    ladder = [[shock, item] for shock, item in zip(shocks, items, strict=True)]
    item, _ = world.derived(
        "sensitivity.kink_locator",
        {"ladder": ladder},
        label=f"Shock where the slope of {_phrase(items[0].label)} changes most",
        unit="fraction",
        sign="signed_movement",
        select="shock",
    )
    return [item]


def _bridge(
    world: DemoWorld, items: list[EvidenceItem], params: dict[str, Any]
) -> list[EvidenceItem]:
    """`crossbasis.bridge` with explicit labels: IFRS 17 items, then Solvency II items."""
    labels = list(params["labels"])
    split = int(params["split_at"])
    arguments: dict[str, Any] = {
        "items_a": dict(zip(labels[:split], items[:split], strict=True)),
        "items_b": dict(zip(labels[split:], items[split:], strict=True)),
    }
    raw = raw_result("crossbasis.bridge", arguments)
    out: list[EvidenceItem] = []
    for index, line in enumerate(raw):
        for basis, regime in (("ifrs", "IFRS 17"), ("sii", "Solvency II")):
            if getattr(line, basis) is None:
                continue
            item, _ = world.derived(
                "crossbasis.bridge",
                arguments,
                label=f"{line.line}, {regime} side of the cross-basis bridge",
                unit=items[0].unit,
                sign="signed_movement",
                select=_field_of_row(index, basis),
                filters={"step": line.line, "basis": basis},
                measure="crossbasis.bridge",
            )
            out.append(item)
    return out


def _diversification(
    world: DemoWorld, items: list[EvidenceItem], params: dict[str, Any]
) -> list[EvidenceItem]:
    """`crossbasis.diversification`: combined capital less the modules, named by the semantic
    derived measure whose inputs these are (as the data server names it)."""
    combined, *modules = items
    inputs = tuple(item.measure for item in items)
    known = next(
        (
            m
            for m in world.semantic.measures.values()
            if m.function == "crossbasis.diversification" and m.inputs == inputs
        ),
        None,
    )
    item, _ = world.derived(
        "crossbasis.diversification",
        {"combined": combined, "modules": modules},
        label=known.label if known else "Diversification",
        unit=combined.unit,
        sign=known.sign if known else "signed_movement",
        measure=known.key if known else "crossbasis.diversification",
    )
    return [item]


def _field_of_row(index: int, name: str) -> Callable[[Any], float | None]:
    def pick(result: Any) -> float | None:
        value = getattr(result[index], name)
        return None if value is None else float(value)

    return pick


ANALYTIC_ADAPTERS: dict[str, Adapter] = {
    "crossbasis.bridge": _bridge,
    "crossbasis.diversification": _diversification,
    "attribution.delta": _delta,
    "attribution.pct_change": _pct,
    "identities.check_sum": _check_sum,
    "attribution.rank_drivers": _rank,
    "attribution.sequential": _sequential,
    "ratios.book_ratio": _book_ratio,
    "floors.bite": _bite,
    "sensitivity.directional": _directional,
    "sensitivity.asymmetry_ratio": _scalar_analytic(
        "sensitivity.asymmetry_ratio", "Asymmetry ratio", "ratio", "book_ratio"
    ),
    "sensitivity.convexity": _scalar_analytic(
        "sensitivity.convexity", "Convexity", "ratio", "signed_movement"
    ),
    "sensitivity.effective_duration": _scalar_analytic(
        "sensitivity.effective_duration",
        "Effective duration",
        EFFECTIVE_DURATION_UNIT,
        "signed_movement",
    ),
    "sensitivity.kink_locator": _kink,
}


def _phrase(text: str) -> str:
    return text[:1].lower() + text[1:] if text[:2] != text[:2].upper() else text


# The gateway --------------------------------------------------------------------------------

SERVER_TOOLS: dict[str, tuple[str, ...]] = {
    DATA: (
        "list_runs",
        "get_measure",
        "compare_runs",
        "attribute_movement",
        "get_rollforward",
        "run_analytic",
        "get_evidence",
    ),
    ENGINE: (
        "describe_capabilities",
        "list_templates",
        "submit_aoc",
        "submit_shock_ladder",
        "submit_run",
        "submit_cohort_rerun",
        "issue_approval",
        "wait_job",
        "get_job",
        "get_run",
        "get_run_standing",
        "get_aoc_result",
    ),
    DOCS: (
        "search_methodology",
        "get_passage",
        "explain_formula",
        "get_run_settings_explained",
        "get_regulatory_reference",
        "get_governance_record",
    ),
}


def jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, Mapping):
        return {str(k): jsonable(v) for k, v in value.items()}
    return value


@dataclass
class Recorded:
    server: str
    tool: str
    arguments: dict[str, Any]
    response: Any


class WorldGateway:
    """Serves a `DemoWorld` through the `ToolGateway` protocol and records every call."""

    def __init__(self, world: DemoWorld | None = None) -> None:
        self.world = world or DemoWorld()
        self.recorded: list[Recorded] = []

    def list_tools(self, server: str) -> list[str]:
        return list(SERVER_TOOLS.get(server, ()))

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any:
        from avk_agents.agents.gateway import ToolCallFailed

        arguments = json.loads(json.dumps(arguments))
        if tool not in SERVER_TOOLS.get(server, ()):
            result: Any = ToolError(code="not_found", message=f"no tool {server}/{tool}")
        else:
            result = getattr(self.world, tool)(**arguments)
        if isinstance(result, ToolError):
            error = result.model_copy(update={"tool": f"{server}/{tool}@{VERSION}"})
            self.recorded.append(
                Recorded(server, tool, arguments, {"tool_error": error.model_dump(mode="json")})
            )
            raise ToolCallFailed(error)
        response = jsonable(result)
        self.recorded.append(Recorded(server, tool, arguments, response))
        return json.loads(json.dumps(response))


def fixture_document(name: str, description: str, recorded: Sequence[Recorded]) -> dict[str, Any]:
    """Group recorded calls by key, responses in call order (the `FakeGateway` format)."""
    from avk_agents.agents.gateway import call_key

    entries: dict[str, dict[str, Any]] = {}
    for call in recorded:
        key = call_key(call.server, call.tool, call.arguments)
        entry = entries.setdefault(
            key,
            {
                "server": call.server,
                "tool": call.tool,
                "arguments": call.arguments,
                "responses": [],
            },
        )
        entry["responses"].append(call.response)
    for entry in entries.values():
        # FakeGateway repeats the last response, so trailing repeats need not be stored.
        responses = entry["responses"]
        while len(responses) > 1 and responses[-1] == responses[-2]:
            responses.pop()
    return {"name": name, "description": description, "calls": list(entries.values())}


def write_fixture(path: Path, document: Mapping[str, Any]) -> None:
    """Compact JSON with one recorded call per line, so a re-recording diffs call by call."""
    head = {key: value for key, value in document.items() if key != "calls"}
    lines = [_compact(call) for call in document["calls"]]
    text = _compact(head)[:-1] + ',"calls":[\n' + ",\n".join(lines) + "\n]}\n"
    path.write_text(text, encoding="utf-8")


def _compact(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))
