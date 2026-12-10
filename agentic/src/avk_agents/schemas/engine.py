"""Run specifications and job contracts for valuation-engine-mcp (plan section 6.1).

M0 defines and validates these models; the server, queue and spec builder that use them are
milestone M2. Bounds here are agent-layer guardrails (G-4, G-7), narrower than the engine's own
case contract in src/avk/runs/cases.py, which they mirror field by field.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from .provenance import Frozen, RunId, RunRef, RunType

ProductCode = Literal[
    "TERM",
    "ACCIDENTAL_DEATH_RIDER",
    "CRITICAL_ILLNESS_RIDER",
    "DISABILITY_RIDER",
    "CREDIT_LIFE",
    "UNIT_LINKED",
    "PARTICIPATING",
    "UNIVERSAL_LIFE",
    "NONPAR_SAVINGS",
    "DEFERRED_ANNUITY",
    "IMMEDIATE_ANNUITY",
]
ShockRisk = Literal["mortality", "morbidity", "lapse", "expense", "inflation", "interest", "equity"]
Base = Literal["reserving", "be", "mc"]

# Additive bounds per risk (G-4). Equity is a fall in [0, 0.6); the engine allows [0, 1).
ADDITIVE_LIMITS: dict[str, tuple[float, float]] = {
    "interest": (-0.03, 0.03),
    "inflation": (-0.02, 0.03),
    "equity": (0.0, 0.6),
}
DEFAULT_ADDITIVE_LIMIT = (-0.05, 0.05)
MULTIPLIER_LIMIT = (0.5, 2.0)


class Predicate(Frozen):
    field: str  # validated against the product's policy-table contract
    op: Literal["eq", "ne", "in", "between", "ge", "le"]
    values: tuple[str | int | float, ...] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def arity(self) -> Predicate:
        expected = {"eq": 1, "ne": 1, "ge": 1, "le": 1, "between": 2}.get(self.op)
        if expected is not None and len(self.values) != expected:
            raise ValueError(f"{self.op} takes {expected} value(s)")
        return self


class PolicyFilter(Frozen):
    """A cohort, compiled to a Polars expression by code (never eval). The filtered tape is
    written as a derived artefact with its own SHA-256 and the predicate in provenance."""

    predicates: tuple[Predicate, ...] = Field(min_length=1, max_length=10)
    max_policies: int = Field(default=20_000, ge=1, le=1_000_000)


class ShockSpec(Frozen):
    """Mirrors the case contract in src/avk/runs/cases.py; bounds are agent-layer guardrails."""

    risk: ShockRisk
    additive: float = 0.0
    multiplicative: float = 1.0
    start_month: int | None = Field(default=None, ge=1)
    end_month: int | Literal["last"] | None = None
    maximum_decrease: float | None = Field(default=None, ge=0, le=1)  # lapse only

    @model_validator(mode="after")
    def bounded(self) -> ShockSpec:
        lo, hi = ADDITIVE_LIMITS.get(self.risk, DEFAULT_ADDITIVE_LIMIT)
        within = lo <= self.additive < hi if self.risk == "equity" else lo <= self.additive <= hi
        m_lo, m_hi = MULTIPLIER_LIMIT
        if not within or not m_lo <= self.multiplicative <= m_hi:
            raise ValueError(f"{self.risk} shock outside the on-demand guardrail")
        if self.risk == "equity" and (
            self.multiplicative != 1.0 or self.start_month is not None or self.end_month
        ):
            # cases.py accepts exactly {"Additive"} for equity: an immediate fall.
            raise ValueError("equity shock takes an additive fall only")
        if (self.start_month is None) != (self.end_month is None):
            raise ValueError("a shock window needs both start_month and end_month")
        if self.maximum_decrease is not None and self.risk != "lapse":
            raise ValueError("maximum_decrease applies to lapse shocks only")
        return self


class CaseSpec(Frozen):
    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 _.+-]{0,40}$")
    shocks: tuple[ShockSpec, ...] = ()
    mass_lapse: float = Field(default=0.0, ge=0, le=1)
    replacements: dict[str, str] = {}  # logical name -> registered artefact id


class ScenarioSpec(Frozen):
    source: Literal["deterministic", "registered_parquet", "generator"]
    artefact_id: str | None = None  # for registered_parquet
    paths: int = Field(default=1, ge=1, le=1000)
    seed: int | None = None
    measure: Literal["real_world", "risk_neutral"] | None = None

    @model_validator(mode="after")
    def consistent(self) -> ScenarioSpec:
        if (self.source == "registered_parquet") != (self.artefact_id is not None):
            raise ValueError("artefact_id is required for, and only for, registered_parquet")
        if self.source == "deterministic" and self.paths != 1:
            raise ValueError("deterministic scenarios have one path")
        return self


class RunSpec(Frozen):
    template_id: str  # e.g. "ul-official-2025-12-31@1"
    run_type: RunType
    product: ProductCode
    valuation_date: date | None = None  # None: the template's date
    assumption_set_id: str | None = None  # None: the template's own set
    replacements: dict[str, str] = {}  # logical name -> registered artefact id (no raw paths)
    parameter_overrides: dict[str, float] = {}  # product_parameters, checked against the kernel
    policy_filter: PolicyFilter | None = None
    cases: tuple[CaseSpec, ...] = Field(default=(), max_length=25)
    stress_set_id: str | None = None  # registered preset, e.g. "solvency_ii_unit_linked@pkg"
    scenarios: ScenarioSpec = ScenarioSpec(source="deterministic")
    output_detail: Literal["aggregate", "seriatim", "policy_month"] = "seriatim"
    diagnostics: bool = False  # small books only (guardrail G-7)


class ProductCapabilities(Frozen):
    run_types: tuple[RunType, ...]
    native_cases: bool  # False for UNIT_LINKED (gap G2)
    supported_shocks: tuple[ShockRisk, ...]
    bases: tuple[Base, ...]
    ifrs17_model: Literal["GMM", "VFA"] | None  # None: the product has no IFRS 17 run type
    capital_step: int | None  # None: the product has no StressCapital run type
    seriatim_step: int
    case_impact_metrics: tuple[str, ...]

    @model_validator(mode="after")
    def consistent(self) -> ProductCapabilities:
        if (self.ifrs17_model is None) == ("IFRS17" in self.run_types):
            raise ValueError("ifrs17_model is set exactly when IFRS17 is a run type")
        if (self.capital_step is None) == ("StressCapital" in self.run_types):
            raise ValueError("capital_step is set exactly when StressCapital is a run type")
        if self.native_cases != ("Sensitivities" in self.run_types):
            raise ValueError("native Cases and the Sensitivities run type go together")
        if self.native_cases != bool(self.case_impact_metrics):
            raise ValueError("case-impact metrics are listed exactly when Cases complete")
        return self


class CapabilityMatrix(Frozen):
    products: dict[ProductCode, ProductCapabilities]

    def product(self, code: str) -> ProductCapabilities:
        for key, capabilities in self.products.items():
            if key == code:
                return capabilities
        raise KeyError(f"no capabilities for product {code!r}")


class CostEstimate(Frozen):
    compute_class: Literal["light", "standard", "heavy"]
    projections: int  # (1 + cases) x paths x products
    policy_months: int
    estimated_seconds: float
    cold_compile_risk: bool  # kernel identity absent from the warm cache
    requires_approval_by: Literal["none", "requester", "reviewer"]
    basis: str  # coefficients and the run ids they were fitted on


class ValidationReport(Frozen):
    ok: bool
    engine_checks: tuple[str, ...]  # avk.api.preflight messages
    agent_rule_violations: tuple[str, ...]  # capability, guardrail and entitlement rules
    resolved_config_sha256: str | None
    estimate: CostEstimate | None


JobState = Literal[
    "queued",
    "awaiting_approval",
    "validating",
    "compiling",
    "projecting",
    "ingesting",
    "completed",
    "failed",
    "cancelled",
    "timed_out",
]


class JobTicket(Frozen):
    job_id: str
    run_ids: tuple[RunId, ...]  # several for composite jobs
    state: JobState
    deduplicated: bool  # True when an identical spec already ran
    estimate: CostEstimate


class JobStatus(Frozen):
    job_id: str
    state: JobState
    stage: str | None  # verbatim run_status.json stage
    completed_runs: tuple[RunRef, ...] = ()
    elapsed_seconds: float
    error: str | None = None  # error.log first line, pseudonymised


class ShockLadderRequest(Frozen):
    base: RunSpec  # run_type Valuation or Sensitivities
    risk: Literal["interest", "equity", "lapse", "mortality", "expense"]
    magnitudes: tuple[float, ...] = Field(min_length=1, max_length=8)  # e.g. (-0.02, 0.02)
    mode: Literal["additive", "multiplicative"] = "additive"
    include_base: bool = True

    @model_validator(mode="after")
    def valuation_base(self) -> ShockLadderRequest:
        if self.base.run_type not in ("Valuation", "Sensitivities"):
            raise ValueError("a shock ladder starts from a Valuation or Sensitivities spec")
        if len(set(self.magnitudes)) != len(self.magnitudes):
            raise ValueError("ladder magnitudes must be distinct")
        return self


AocGroup = Literal[
    "valuation_date_and_policy_data",
    "economic",
    "demographic",
    "expense",
    "product_parameters",
    "methodology",
]


class AocStep(Frozen):
    name: str  # "Data roll-forward", "Economic", "Demographic", ...
    switch_to_closing: tuple[AocGroup, ...] = Field(min_length=1)


class AocRequest(Frozen):
    opening_template_id: str
    closing_template_id: str
    steps: tuple[AocStep, ...] = Field(min_length=1, max_length=8)  # order is a methodology choice
    policy_filter: PolicyFilter | None = None
    reproduce_official: bool = True  # reproduction check P7
    include_expected_rollforward: bool = True  # opening projection at step 1 + elapsed months

    @model_validator(mode="after")
    def each_group_once(self) -> AocRequest:
        groups = [group for step in self.steps for group in step.switch_to_closing]
        if len(groups) != len(set(groups)):
            raise ValueError("each input group switches to closing in exactly one step")
        return self
