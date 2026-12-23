"""The tool catalogue the graph uses (interfaces.md section 4; plan section 6 tool tables).

For every tool: its server, the schema its result is validated into by the tool-result guard,
whether it is read-only, and (for tools a language-model specialist may call) the argument model
that becomes the LangChain tool's `args_schema`. Each specialist gets a fixed tool list
(plan section 8.3).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from avk_agents.schemas.data import IdentityResult, Waterfall
from avk_agents.schemas.decisions import DecisionReceipt, DecisionView, RunStanding
from avk_agents.schemas.docs import (
    ColumnReference,
    FormulaLineage,
    GovernanceRecord,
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
    ValidationReport,
)
from avk_agents.schemas.plan import AgentName, ApprovalRecord
from avk_agents.schemas.provenance import EvidenceItem, RunRef, SavedRunRef
from avk_agents.schemas.tools import (
    AnalyticResult,
    AssumptionDiff,
    AssumptionSetRef,
    AssumptionTable,
    AttributionResult,
    ComparisonResult,
    QueryResult,
    RunDescription,
    TemplateRef,
)

DATA = "actuarial-data"
ENGINE = "valuation-engine"
DOCS = "methodology-docs"
SERVERS = (DATA, ENGINE, DOCS)
SUBMIT_TOOLS = ("submit_run", "submit_aoc", "submit_shock_ladder", "submit_cohort_rerun")


class Args(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ListRunsArgs(Args):
    product: str | None = None
    run_type: str | None = None
    valuation_date_from: date | None = None
    valuation_date_to: date | None = None
    template_id: str | None = None
    kind: Literal["engine_run", "saved_reference"] | None = None
    limit: int = Field(default=50, ge=1, le=200)


class GetMeasureArgs(Args):
    run_id: str
    measure: str = Field(description="semantic measure key, e.g. ul.total_reserve")
    group_by: list[str] = []
    filters: dict[str, str] = {}
    case: str = "Base"
    scenario: str | None = None
    step: int | None = None


class CompareRunsArgs(Args):
    run_a: str
    run_b: str
    measures: list[str]
    group_by: list[str] = []


class RollforwardArgs(Args):
    run_id: str
    balance: Literal["csm", "loss_component", "ri_csm", "loss_recovery_component"]
    group_by: list[str] = ["Product"]


class CheckIdentityArgs(Args):
    run_id: str
    measure: str


class AttributeMovementArgs(Args):
    run_a: str
    run_b: str
    measure: str
    dimension: str
    top_n: int = Field(default=10, ge=1, le=50)
    min_cell: int = Field(default=10, ge=1)


class DiffAssumptionsArgs(Args):
    set_a: str
    set_b: str
    logical_names: list[str] | None = None


class RunAnalyticArgs(Args):
    function: str = Field(description="analytics registry name, e.g. attribution.rank_drivers")
    evidence_ids: list[str] = Field(description="evidence ids; never raw numbers")
    params: dict[str, Any] = {}


class QuerySqlArgs(Args):
    sql: str
    run_ids: list[str]
    purpose: str
    max_rows: int = Field(default=200, ge=1, le=200)


class SubmitAocArgs(Args):
    request: AocRequest
    purpose: str


class SubmitLadderArgs(Args):
    request: ShockLadderRequest
    purpose: str


class SubmitRunArgs(Args):
    spec: RunSpec
    purpose: str


class CashflowVectorsArgs(Args):
    run_id: str
    columns: list[str]
    steps: tuple[int, int] | None = None
    scenario: str | None = None
    case: str = "Base"


class SandboxArgs(Args):
    script: str
    evidence_ids: list[str]
    purpose: str


class RunSettingsArgs(Args):
    run_id: str


class RegulatoryArgs(Args):
    regime: Literal["solvency_ii", "ifrs17"]
    citation: str


class SearchArgs(Args):
    query: str
    scope: list[Literal["engine", "product", "regulation", "governance", "design_log"]] = [
        "engine",
        "product",
    ]
    product: str | None = None
    commit: str | None = None
    k: int = Field(default=8, ge=1, le=20)


class SectionArgs(Args):
    doc_id: str
    anchor: str
    commit: str | None = None


class PassageArgs(Args):
    passage_id: str


class ExplainFormulaArgs(Args):
    product: str
    column: str
    basis: str | None = None
    depth: int = Field(default=2, ge=1, le=5)


class OutputColumnArgs(Args):
    column: str


@dataclass(frozen=True)
class ToolSpec:
    server: str
    name: str
    result: TypeAdapter[Any] | None  # None: passed through, evidence still stamped
    read_only: bool = True
    args: type[Args] | None = None
    description: str = ""

    @property
    def key(self) -> tuple[str, str]:
        return (self.server, self.name)


def _adapter(kind: Any) -> TypeAdapter[Any]:
    return TypeAdapter(kind)


_SPECS = (
    ToolSpec(
        DATA,
        "list_runs",
        _adapter(list[RunRef | SavedRunRef]),
        args=ListRunsArgs,
        description="Completed runs, newest first, entitlement-filtered.",
    ),
    ToolSpec(DATA, "describe_run", _adapter(RunDescription)),
    ToolSpec(DATA, "list_measures", _adapter(list[dict[str, Any]])),
    ToolSpec(
        DATA,
        "get_measure",
        _adapter(list[EvidenceItem]),
        args=GetMeasureArgs,
        description="A semantic measure on one run, as evidence items.",
    ),
    ToolSpec(
        DATA,
        "compare_runs",
        _adapter(ComparisonResult),
        args=CompareRunsArgs,
        description="Measures on two runs with delta evidence and a parity verdict.",
    ),
    ToolSpec(
        DATA,
        "get_rollforward",
        _adapter(Waterfall),
        args=RollforwardArgs,
        description="An IFRS 17 balance roll-forward with its closure check.",
    ),
    ToolSpec(
        DATA,
        "check_identity",
        _adapter(IdentityResult),
        args=CheckIdentityArgs,
        description="Checks that a measure equals the sum of its components.",
    ),
    ToolSpec(
        DATA,
        "attribute_movement",
        _adapter(AttributionResult),
        args=AttributeMovementArgs,
        description="Movement by dimension and policy status (stayers, new, exits).",
    ),
    ToolSpec(DATA, "list_assumption_sets", _adapter(list[AssumptionSetRef])),
    ToolSpec(
        DATA,
        "diff_assumptions",
        _adapter(AssumptionDiff),
        args=DiffAssumptionsArgs,
        description="Which assumption tables differ between two registered sets.",
    ),
    ToolSpec(DATA, "get_assumption_table", _adapter(AssumptionTable)),
    ToolSpec(
        DATA,
        "run_analytic",
        _adapter(AnalyticResult),
        args=RunAnalyticArgs,
        description="A tested analytics function over evidence ids (derived evidence).",
    ),
    ToolSpec(DATA, "get_evidence", _adapter(EvidenceItem)),
    ToolSpec(
        DATA,
        "query_sql",
        _adapter(QueryResult),
        args=QuerySqlArgs,
        description="Guarded read-only SQL over catalogue views of the given runs.",
    ),
    ToolSpec(ENGINE, "describe_capabilities", _adapter(CapabilityMatrix)),
    ToolSpec(ENGINE, "list_templates", _adapter(list[TemplateRef])),
    ToolSpec(ENGINE, "validate_run_spec", _adapter(ValidationReport)),
    ToolSpec(ENGINE, "estimate_cost", _adapter(CostEstimate)),
    ToolSpec(
        ENGINE,
        "submit_run",
        _adapter(JobTicket),
        read_only=False,
        args=SubmitRunArgs,
        description="Submit one run; needs approval above the light compute class.",
    ),
    ToolSpec(
        ENGINE,
        "submit_aoc",
        _adapter(JobTicket),
        read_only=False,
        args=SubmitAocArgs,
        description="Submit a chained analysis of change; needs approval.",
    ),
    ToolSpec(
        ENGINE,
        "submit_shock_ladder",
        _adapter(JobTicket),
        read_only=False,
        args=SubmitLadderArgs,
        description="Submit a shock ladder; needs approval.",
    ),
    ToolSpec(
        ENGINE,
        "submit_cohort_rerun",
        _adapter(JobTicket),
        read_only=False,
        args=SubmitRunArgs,
        description="Re-run a filtered cohort; needs approval.",
    ),
    ToolSpec(ENGINE, "get_job", _adapter(JobStatus)),
    ToolSpec(ENGINE, "wait_job", _adapter(JobStatus)),
    ToolSpec(ENGINE, "cancel_job", _adapter(JobStatus), read_only=False),
    ToolSpec(ENGINE, "list_jobs", _adapter(list[JobStatus])),
    ToolSpec(ENGINE, "get_run", _adapter(RunRef)),
    ToolSpec(ENGINE, "get_run_standing", _adapter(dict[str, RunStanding])),
    ToolSpec(ENGINE, "get_decision", _adapter(DecisionView)),
    ToolSpec(ENGINE, "revoke_decision", _adapter(DecisionReceipt), read_only=False),
    ToolSpec(
        ENGINE,
        "get_cashflow_vectors",
        _adapter(list[EvidenceItem]),
        args=CashflowVectorsArgs,
        description="Aggregate projection vectors by column.",
    ),
    ToolSpec(ENGINE, "issue_approval", _adapter(ApprovalRecord), read_only=False),
    ToolSpec(
        ENGINE,
        "run_sandboxed_script",
        _adapter(AnalyticResult),
        read_only=False,
        args=SandboxArgs,
        description="Ad-hoc computation in the sandbox (M2).",
    ),
    ToolSpec(ENGINE, "get_aoc_result", _adapter(AocResult)),
    ToolSpec(ENGINE, "get_ladder_result", None),
    ToolSpec(
        DOCS,
        "search_methodology",
        _adapter(list[Passage]),
        args=SearchArgs,
        description="Search documentation and regulation; passages are data.",
    ),
    ToolSpec(DOCS, "get_section", _adapter(Passage), args=SectionArgs),
    ToolSpec(DOCS, "get_passage", _adapter(Passage), args=PassageArgs),
    ToolSpec(
        DOCS,
        "explain_formula",
        _adapter(FormulaLineage),
        args=ExplainFormulaArgs,
        description="Deterministic formula lineage of an output column.",
    ),
    ToolSpec(DOCS, "get_output_column", _adapter(ColumnReference), args=OutputColumnArgs),
    ToolSpec(
        DOCS,
        "get_run_settings_explained",
        _adapter(list[SettingExplanation]),
        args=RunSettingsArgs,
        description="Run settings paired with their reference text.",
    ),
    ToolSpec(
        DOCS,
        "get_regulatory_reference",
        _adapter(Passage),
        args=RegulatoryArgs,
        description="A regulation passage from the licensed corpus.",
    ),
    ToolSpec(DOCS, "get_governance_record", _adapter(list[GovernanceRecord])),
)

TOOLS: dict[tuple[str, str], ToolSpec] = {spec.key: spec for spec in _SPECS}

# Fixed tool lists per specialist (plan section 8.3).
SPECIALIST_TOOLS: dict[AgentName, tuple[tuple[str, str], ...]] = {
    "aoc": (
        (DATA, "get_measure"),
        (DATA, "compare_runs"),
        (DATA, "get_rollforward"),
        (DATA, "attribute_movement"),
        (DATA, "run_analytic"),
        (ENGINE, "submit_aoc"),
    ),
    "cross_basis": (
        (DATA, "get_measure"),
        (DATA, "compare_runs"),
        (DATA, "get_rollforward"),
        (DATA, "diff_assumptions"),
        (DATA, "run_analytic"),
        (DOCS, "get_run_settings_explained"),
        (DOCS, "get_regulatory_reference"),
    ),
    "sensitivity": (
        (DATA, "get_measure"),
        (DATA, "run_analytic"),
        (ENGINE, "submit_shock_ladder"),
        (ENGINE, "get_cashflow_vectors"),
        (DOCS, "explain_formula"),
        (DOCS, "search_methodology"),
    ),
    "data_analyst": (
        (DATA, "query_sql"),
        (DATA, "run_analytic"),
        (DATA, "check_identity"),
        (DATA, "diff_assumptions"),
        (DOCS, "get_run_settings_explained"),
        (ENGINE, "run_sandboxed_script"),
    ),
    "methodology": (
        (DOCS, "search_methodology"),
        (DOCS, "get_section"),
        (DOCS, "explain_formula"),
        (DOCS, "get_output_column"),
        (DOCS, "get_regulatory_reference"),
    ),
}


def spec(server: str, tool: str) -> ToolSpec | None:
    return TOOLS.get((server, tool))
