"""Run specifications and job contracts for valuation-engine-mcp (plan section 6.1).

M0 defines and validates these models; the server, queue and spec builder that use them are
milestone M2. Bounds here are agent-layer guardrails (G-4, G-7), narrower than the engine's own
case contract in src/avk/runs/cases.py, which they mirror field by field.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from .provenance import EvidenceItem, Frozen, RunId, RunRef, RunType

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
    # WP3 (additive): the hash an approval token must be bound to (issue_approval), and the
    # job kind, so a client can ask for the right approval and the right result tool.
    spec_sha256: str | None = None
    kind: Literal["run", "cohort", "shock_ladder", "aoc"] = "run"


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


# WP3 additions (plan sections 6.1, 8.5 and 9.1-9.3): artefacts, approvals and the results of
# composite jobs. All additive; nothing above changes shape.

ArtefactKind = Literal["curve", "policy_tape", "assumption_table", "parameters"]


class ArtefactRef(Frozen):
    """A derived input made by a deterministic transform (G-5), stored once per content.

    `artefact_id` hashes the content digest together with the transform, its inputs and its
    parameters, so the same transform of the same inputs always gives the same id."""

    artefact_id: str = Field(pattern=r"^art_[0-9a-f]{16}$")
    kind: ArtefactKind
    logical_name: str  # the engine input it replaces, e.g. "interest_rates", "policies_ul"
    product: str
    file_name: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    rows: int
    transform: str  # e.g. "avk_agents.transforms.derive_shocked_curve"
    transform_version: str
    inputs: dict[str, str]  # input name -> sha256 (template tables, other artefacts)
    parameters: dict[str, Any]  # canonical JSON of the transform's arguments
    approval: Literal["pending", "approved"] = "pending"
    approved_by: str | None = None  # user who approved the digest (G-5)


ApprovalDecision = Literal["approve", "reject"]


class ApprovalRecord(Frozen):
    """A decision on a job's spec hash (plan section 8.5, approve_compute).

    The token is HMAC-SHA256 over `spec_sha256|user_id|role|expiry` with the workspace key;
    `user_id` is the requester who may submit with it, `role` the approver's role."""

    approval_id: str
    spec_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: ApprovalDecision
    approver: str
    approver_role: str
    requester: str
    note: str = ""
    decided_at: datetime
    expires_at: datetime | None = None
    token: str | None = None  # only for an approval


class StepRun(Frozen):
    """One run (or one case of a run) in an agent-built chain or ladder."""

    index: int
    name: str
    run_id: RunId
    case: str = "Base"  # case folder of a native Sensitivities run; "Base" otherwise
    switched: tuple[AocGroup, ...] = ()  # AoC: groups on their closing version in this run


class TelescopingCheck(Frozen):
    opening: float
    closing: float
    total: float
    residual: float  # sum of step movements - (closing - opening), exactly rounded
    allowed: float  # value-class tolerance
    telescopes: bool
    evidence_id: str  # derived item: analytics.attribution.sequential, select residual


class ReproductionCheck(Frozen):
    """Audit check A6: an agent-built run against the official run it must reproduce."""

    role: Literal["opening", "closing", "base"]
    candidate_run_id: RunId
    candidate_case: str
    official_run_id: RunId
    tables: tuple[str, ...]  # compared tables (official names)
    verdict: Literal["bitwise", "within_tolerance", "different"]
    errors: tuple[str, ...] = ()


class AocMeasureResult(Frozen):
    column: str  # aggregate output column, e.g. cashflows_total_reserve_reserving
    step: int  # projection step read
    values: tuple[EvidenceItem, ...]  # V(S0) .. V(Sn)
    movements: tuple[EvidenceItem, ...]  # V(Sk) - V(Sk-1), k = 1..n
    telescoping: TelescopingCheck
    primary_driver: str | None  # analytics.attribution.rank_drivers; None on a tie
    tied: tuple[str, ...] = ()
    # include_expected_rollforward: the official opening run's projection at the closing date
    # (step + elapsed months), which separates expected run-off from experience.
    expected_rollforward: EvidenceItem | None = None
    elapsed_months: int | None = None


class AocResult(Frozen):
    job_id: str
    product: str
    mechanism: Literal["native_cases", "chained_valuations"]
    opening_template_id: str
    closing_template_id: str
    official_opening_run_id: RunId
    official_closing_run_id: RunId
    steps: tuple[StepRun, ...]  # S0 .. Sn
    measures: tuple[AocMeasureResult, ...]
    reproduction: tuple[ReproductionCheck, ...]
    reproduced: bool  # every A6 verdict is bitwise or within tolerance
    notes: tuple[str, ...] = ()


class LadderPoint(Frozen):
    magnitude: float  # 0.0 for the base
    run_id: RunId
    case: str = "Base"
    artefact_id: str | None = None  # derived curve (UNIT_LINKED interest ladder)
    values: tuple[EvidenceItem, ...]  # one per ladder column, in LadderResult.columns order


class LadderResult(Frozen):
    job_id: str
    product: str
    risk: str
    mode: Literal["additive", "multiplicative"]
    mechanism: Literal["native_cases", "derived_curve_valuations"]
    step: int
    columns: tuple[str, ...]
    points: tuple[LadderPoint, ...]  # base first, then magnitudes in ascending order
    notes: tuple[str, ...] = ()
