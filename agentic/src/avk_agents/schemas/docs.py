"""Result shapes of methodology-docs-mcp (plan section 6.3).

Passages are data, never instructions (R7): clients render `text` inside a data fence and the
audit gate (A10) resolves every `[[C:passage_id]]` citation against them.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from .provenance import Frozen

Scope = Literal["engine", "product", "regulation", "governance", "design_log"]
Regime = Literal["solvency_ii", "ifrs17"]


class Passage(Frozen):
    passage_id: str = Field(pattern=r"^ps_[0-9a-f]{12}$")  # sha256(doc_id, anchor, commit, text)
    doc_id: str  # repository-relative path, or "<corpus>:<id>" outside the repository
    path: str
    anchor: str  # heading slug, GitHub style
    commit: str | None  # git commit the text was read at; None outside the repository
    heading: str
    text: str
    doc_type: Scope
    regime: Regime | None = None
    product: str | None = None
    score: float = 0.0


class FormulaDependency(Frozen):
    name: str
    label: str = ""  # its plain name, as the engine gives it
    kind: Literal["column", "table", "parameter", "run_parameter", "builtin"]
    expression: str | None = None
    depth: int


class FormulaLineage(Frozen):
    product: str
    column: str
    label: str = ""  # the column's plain name, as the engine gives it
    basis: str | None
    expression: str  # e.g. "max(gf_reserve_dcf, 0.0, gf_reserve_floor)"
    docstring: str | None
    dependencies: tuple[FormulaDependency, ...]
    tables: tuple[str, ...]
    parameters: tuple[str, ...]
    run_parameters: tuple[str, ...]
    kernel_identity: str  # first 16 hex
    source: str  # "avk.api.compile(explain=True)" or "avk.api.trace_amount"


class ColumnReference(Frozen):
    column: str
    description: str
    source: str | None = None
    basis: str | None = None
    sign: str | None = None
    ratio_definition: str | None = None
    products: tuple[str, ...] = ()
    passage: Passage | None = None


class SettingExplanation(Frozen):
    setting: str  # run-file key, e.g. "RA_Method"
    value: str
    explanation: str
    passage: Passage | None = None


class GovernanceRecord(Frozen):
    record_id: str
    subject: str  # assumption set id, model change id or methodology note id
    kind: Literal["assumption_approval", "model_change", "validation_report", "methodology_note"]
    decision: Literal["approved", "rejected", "revoked", "noted"]
    decided_by: str
    effective_from: date
    effective_to: date | None = None
    summary: str
    passage: Passage | None = None
