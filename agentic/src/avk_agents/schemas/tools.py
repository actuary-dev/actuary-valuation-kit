"""Result shapes shared by the three MCP servers and their clients (plan sections 6.0 to 6.2).

Every tool returns one of these Pydantic models (or a list of them), or a `ToolError`. Clients
never parse free text: the graph, the service API and the frontend all read these fields.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import Field

from .provenance import EvidenceItem, Frozen, RunType

Role = Literal["viewer", "requester", "reviewer", "admin"]
ErrorCode = Literal[
    "not_found",
    "invalid_argument",
    "not_entitled",
    "capability",  # the capability matrix refuses the request (G2, G6)
    "guardrail",  # a limit in jobs/limits.py refuses the request
    "approval_required",
    "approval_invalid",
    "sql_refused",
    "engine_config",  # avk ConfigError, message passed through (pseudonymised)
    "engine_input",  # avk InputError, message passed through (pseudonymised)
    "engine_failed",
    "timeout",
    "unavailable",
    "internal",
]


class Principal(Frozen):
    """The caller. Servers filter by it; it is never sent to a model as free text."""

    user_id: str = Field(min_length=1, max_length=64)
    role: Role = "requester"
    products: tuple[str, ...] | None = None  # None: every product
    legal_entities: tuple[str, ...] | None = None  # None: every legal entity

    def may_see(self, product: str) -> bool:
        return self.products is None or product in self.products


class ToolError(Frozen):
    """Returned instead of raising (plan 6.0). `message` never carries real policy numbers."""

    error: Literal[True] = True
    code: ErrorCode
    message: str
    retryable: bool = False
    remediation: str | None = None
    tool: str | None = None  # "server/tool@semver"


class TemplateRef(Frozen):
    """A registered official run file that agent-built runs are materialised from."""

    template_id: str  # "<slug>@<version>", e.g. "ul-demo-valuation@1"
    run_type: RunType
    products: tuple[str, ...]
    valuation_date: date
    assumption_set_id: str | None
    run_file_sha256: str
    input_digests: dict[str, str]  # logical name -> sha256
    source_run_id: str | None  # catalogued run produced from this template, if any
    description: str = ""
    # A reviewer-registered counterfactual variant (plan 9.3, row 8): the official template it
    # varies, and the candidate mechanism it switches off ("N3" guarantees, "N4" dynamic lapse).
    counterfactual_of: str | None = None
    switches_off: str | None = None


class ColumnInfo(Frozen):
    name: str
    dtype: str
    tolerance_class: str  # identifier, text, list, rate, decrement or value
    unit: str | None = None
    sign_convention: str | None = None
    measures: tuple[str, ...] = ()  # semantic keys that read this column


class TableInfo(Frozen):
    name: str  # logical output table, e.g. "aggregate_output"
    view: str  # catalogue view name
    rows: int
    sha256: str
    columns: tuple[ColumnInfo, ...]


class RunDescription(Frozen):
    run_id: str
    kind: Literal["engine_run", "saved_reference"]
    run_type: RunType
    products: tuple[str, ...]
    valuation_date: date | None
    status: str
    tables: tuple[TableInfo, ...]
    settings: dict[str, Any] = {}  # run_record.json settings, empty for saved references
    # Case -> product -> recorded currency (null when not recorded), empty for saved references.
    # Only "Base" and the cases with policy data of their own are listed.
    currencies: dict[str, dict[str, str | None]] = {}


class ParityVerdict(Frozen):
    verdict: Literal["identical", "within_tolerance", "different"]
    tolerance_class: str
    max_abs_diff: float
    allowed: float


class ComparisonRow(Frozen):
    measure: str
    keys: dict[str, str] = {}  # group_by column -> value
    a: EvidenceItem
    b: EvidenceItem
    delta: EvidenceItem  # b - a, from analytics (never computed by a model)
    parity: ParityVerdict


class ComparisonResult(Frozen):
    run_a: str
    run_b: str
    comparable: bool  # same engine build, kernel identity and template lineage (A8)
    comparability_notes: tuple[str, ...] = ()
    rows: tuple[ComparisonRow, ...]


class Contribution(Frozen):
    key: str  # dimension value, or "other" for merged small cells
    status: Literal["stayer", "new", "exit", "all"]
    policies: int
    contribution: EvidenceItem
    rank: int


class AttributionResult(Frozen):
    run_a: str
    run_b: str
    measure: str
    dimension: str
    total: EvidenceItem
    seriatim_reconciles: bool  # sum of seriatim rows equals the aggregate (G8)
    contributions: tuple[Contribution, ...]
    unexplained: EvidenceItem  # unresolved movement in results with a closure verdict
    aggregate_a: EvidenceItem | None = None  # step-matched parent of the total movement
    aggregate_b: EvidenceItem | None = None
    other_attributable: EvidenceItem | None = None
    other_groups: int = 0
    other_policies: int = 0
    suppressed: EvidenceItem | None = None
    suppressed_policies: int | None = None
    closes: bool | None = None


class AssumptionSetRef(Frozen):
    assumption_set_id: str  # "<name>@<version>"
    digest: str
    tables: dict[str, str]  # logical name -> sha256
    approval: Literal["approved", "pending", "revoked", "unregistered"]
    approved_by: str | None = None
    effective_from: date | None = None


class TableDiff(Frozen):
    logical_name: str
    identical: bool
    sha256_a: str | None
    sha256_b: str | None
    changed_cells: int = 0
    summary: dict[str, float] = {}  # e.g. mean_change, max_abs_change, by-axis statistics
    evidence: tuple[EvidenceItem, ...] = ()


class AssumptionDiff(Frozen):
    set_a: str
    set_b: str
    tables: tuple[TableDiff, ...]


class AssumptionTable(Frozen):
    assumption_set_id: str
    logical_name: str
    sha256: str
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    truncated: bool


class QueryResult(Frozen):
    sql: str  # the guarded SQL actually executed (ORDER BY appended when needed)
    query_sha256: str
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]  # at most max_rows reach the model
    row_count: int  # rows materialised
    truncated: bool
    evidence: EvidenceItem  # table-shaped evidence materialised under its id


class AnalyticTablePreview(Frozen):
    evidence_id: str
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    truncated: bool


class AnalyticResult(Frozen):
    function: str  # registry name, e.g. "sensitivity.convexity"
    evidence: tuple[EvidenceItem, ...]  # derived items, parents in provenance.arguments_sha256
    parents: tuple[str, ...]  # evidence ids consumed
    tables: tuple[AnalyticTablePreview, ...] = ()
    primary: str | None = None  # from driver ranking, if uniquely ranked
    tied: tuple[str, ...] = ()
    parity: Literal["bitwise", "within_tolerance", "different"] | None = None
