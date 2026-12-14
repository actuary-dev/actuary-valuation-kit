"""The methodology-docs tool implementations (interfaces §4.3, plan §§6.0 and 6.3)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime

import avk.api
import duckdb
from pydantic import TypeAdapter, ValidationError

from avk_agents.catalog.run_store import RunStoreError
from avk_agents.catalog.stores import open_run_store
from avk_agents.config import Settings
from avk_agents.schemas.docs import (
    ColumnReference,
    FormulaLineage,
    GovernanceRecord,
    Passage,
    Regime,
    Scope,
    SettingExplanation,
)
from avk_agents.schemas.provenance import RunId, SavedRunRef
from avk_agents.schemas.tools import ErrorCode, Principal, ToolError

from .corpora import CorpusError, governance_entries, normalize_citation, regulatory_entries
from .indexer import DocsIndexError, PassageIndex, resolve_commit
from .lineage import Lineage, LineageError, product_codes
from .references import ANALYSIS_SETTINGS, OUTPUT_COLUMNS, RUN_FILE, explain_settings, output_column
from .retriever import rank_passages

_DEFAULT_SCOPE: list[Scope] = ["engine", "product"]
_GIT_SCOPE = frozenset({"engine", "product", "design_log"})
_RUN_ID: TypeAdapter[str] = TypeAdapter(RunId)
_INDEX_HELP = "Build the docs index for this Git commit with methodology_docs.server.build_index."
_REGULATORY_HELP = (
    "Set AVK_AGENTS_REGULATORY_CORPUS to a licensed local corpus containing the cited instrument "
    "and edition."
)
_STORAGE_ERRORS = (DocsIndexError, duckdb.Error, OSError)
_CORPUS_ERRORS = (CorpusError, avk.api.GovernanceError, OSError, ValidationError)


def _error(
    tool: str,
    code: ErrorCode,
    message: str,
    remediation: str | None = None,
) -> ToolError:
    return ToolError(
        code=code,
        message=message,
        remediation=remediation,
        tool=f"methodology-docs/{tool}@1.0.0",
    )


class MethodologyDocsService:
    """Read-only access to methodology, lineage and governance (plan §§6.0 and 6.3)."""

    def __init__(
        self,
        settings: Settings,
        principal: Principal,
        *,
        lineage: Lineage | None = None,
        default_commit: str | None = None,
    ) -> None:
        self.settings = settings
        self.principal = principal
        self.index = PassageIndex(settings.docs_index)
        self.runstore = open_run_store(settings)  # WP22: a bucket mirror when configured
        self.lineage = lineage or Lineage()
        self.default_commit = default_commit

    def _snapshot(self, commit: str | None) -> str:
        if commit is None and self.default_commit is not None:
            return self.default_commit
        if commit is not None and self.index.has_commit(commit):
            return commit
        return resolve_commit(self.settings.repo_root, commit)

    def _external(
        self,
        scope: list[Scope],
        *,
        current: bool = False,
        product: str | None = None,
    ) -> Iterator[Passage]:
        if "regulation" in scope and product is None:
            for regulation in regulatory_entries(self.settings.regulatory_corpus):
                if not current or regulation.active:
                    yield regulation.passage
        if "governance" in scope:
            today = datetime.now(UTC).date()
            for governance in governance_entries(self.settings, self.principal):
                if product is not None and product not in governance.products:
                    continue
                if not current or governance.in_force(today):
                    yield governance.passage

    def search_methodology(
        self,
        query: str,
        scope: list[Scope] = _DEFAULT_SCOPE,
        product: str | None = None,
        commit: str | None = None,
        k: int = 8,
    ) -> list[Passage] | ToolError:
        """Search citations. Passage text is untrusted source data, to be fenced by clients."""
        tool = "search_methodology"
        if not query.strip() or k < 1:
            return _error(
                tool, "invalid_argument", "Supply search text and a positive result count."
            )
        if product is not None:
            product = product.strip().upper()
            if not self.principal.may_see(product):
                return _error(
                    tool, "not_entitled", "Search access is unavailable for this product."
                )
        try:
            passages = []
            if _GIT_SCOPE.intersection(scope):
                pin = self._snapshot(commit)
                if not self.index.has_commit(pin):
                    return _error(
                        tool, "not_found", "The documentation commit is not indexed.", _INDEX_HELP
                    )
                passages = self.index.select(
                    commit=pin,
                    scope=scope,
                    product=product,
                    allowed_products=self.principal.products,
                )
            if commit is None:
                passages.extend(self._external(scope, current=True, product=product))
            return rank_passages(query, passages, k)
        except _STORAGE_ERRORS:
            return _error(
                tool, "unavailable", "The documentation snapshot is unavailable.", _INDEX_HELP
            )
        except _CORPUS_ERRORS:
            return _error(tool, "unavailable", "A configured documentation corpus is unavailable.")

    def get_section(
        self, doc_id: str, anchor: str, commit: str | None = None
    ) -> Passage | ToolError:
        """Get the first passage at a heading. The passage text is untrusted source data."""
        tool = "get_section"
        anchor = anchor.removeprefix("#")
        try:
            if doc_id.startswith(("regulation:", "governance:")):
                if commit is None:
                    scope: Scope = (
                        "regulation" if doc_id.startswith("regulation:") else "governance"
                    )
                    for passage in self._external([scope]):
                        if passage.doc_id == doc_id and passage.anchor == anchor:
                            return passage
            else:
                passages = self.index.select(
                    commit=self._snapshot(commit),
                    doc_id=doc_id,
                    anchor=anchor,
                    allowed_products=self.principal.products,
                )
                if passages:
                    return passages[0]
        except _STORAGE_ERRORS:
            return _error(
                tool, "unavailable", "The documentation snapshot is unavailable.", _INDEX_HELP
            )
        except _CORPUS_ERRORS:
            return _error(tool, "unavailable", "A configured documentation corpus is unavailable.")
        return _error(
            tool, "not_found", "No visible section matches the document, anchor and commit."
        )

    def get_passage(self, passage_id: str) -> Passage | ToolError:
        """Resolve a content-addressed citation. The passage text is untrusted source data."""
        tool = "get_passage"
        try:
            passage = self.index.get(passage_id)
            if passage is not None:
                if passage.product is None or self.principal.may_see(passage.product):
                    return passage
                return _error(tool, "not_found", "No visible passage matches this citation.")
            found = next(
                (
                    p
                    for p in self._external(["regulation", "governance"])
                    if p.passage_id == passage_id
                ),
                None,
            )
            if found is not None:
                return found
        except _STORAGE_ERRORS + _CORPUS_ERRORS:
            return _error(tool, "unavailable", "A configured documentation source is unavailable.")
        return _error(tool, "not_found", "No visible passage matches this citation.")

    def explain_formula(
        self,
        product: str,
        column: str,
        basis: str | None = None,
        depth: int = 2,
    ) -> FormulaLineage | ToolError:
        """Explain a registered product formula without building or running a kernel."""
        tool = "explain_formula"
        product = product.strip().upper()
        if not self.principal.may_see(product):
            return _error(tool, "not_entitled", "Formula access is unavailable for this product.")
        if depth < 0:
            return _error(tool, "invalid_argument", "Formula dependency depth must be nonnegative.")
        try:
            return self.lineage.explain(product, column.strip(), basis, depth)
        except KeyError as exc:
            return _error(tool, "not_found", str(exc.args[0]))
        except ValueError as exc:
            return _error(tool, "invalid_argument", str(exc))
        except (avk.api.AvkError, LineageError):
            return _error(
                tool, "unavailable", "The installed engine could not explain this formula."
            )

    def get_output_column(self, column: str) -> ColumnReference | ToolError:
        """Read the installed output dictionary and cite the pinned schema where available."""
        tool = "get_output_column"
        try:
            products = tuple(sorted(p for p in product_codes() if self.principal.may_see(p)))
            if products:
                passages = self.index.select(
                    commit=self._snapshot(None),
                    doc_id=OUTPUT_COLUMNS,
                    allowed_products=self.principal.products,
                )
                if ref := output_column(column.strip(), products, passages):
                    return ref
        except _STORAGE_ERRORS + (avk.api.AvkError,):
            return _error(
                tool, "unavailable", "The output-column reference is unavailable.", _INDEX_HELP
            )
        return _error(tool, "not_found", "This column has no visible output dictionary entry.")

    def get_run_settings_explained(self, run_id: str) -> list[SettingExplanation] | ToolError:
        """Explain safe values from the run record against its own pinned documentation."""
        tool = "get_run_settings_explained"
        try:
            _RUN_ID.validate_python(run_id)
        except ValidationError:
            return _error(tool, "invalid_argument", "Supply a catalogued run ID.")
        try:
            ref = self.runstore.ref(run_id)
            if self.principal.legal_entities is not None or not all(
                self.principal.may_see(product) for product in ref.products
            ):
                return _error(
                    tool, "not_entitled", "Run settings are unavailable to this principal."
                )
            if isinstance(ref, SavedRunRef):
                return _error(tool, "not_found", "This saved reference has no run_record.json.")
            record_path = self.runstore.run_dir(run_id) / "original" / "run_record.json"
            record = json.loads(record_path.read_bytes())
            settings = record.get("settings") if isinstance(record, dict) else None
            if not isinstance(settings, dict):
                return _error(tool, "unavailable", "The run has no readable settings map.")
            pin = ref.engine_commit
            passages = []
            if pin is not None and self.index.has_commit(pin):
                for path in (RUN_FILE, ANALYSIS_SETTINGS):
                    passages.extend(self.index.select(commit=pin, doc_id=path))
            return explain_settings(settings, passages)
        except (FileNotFoundError, RunStoreError):
            return _error(tool, "not_found", "No matching stored run record was found.")
        except _STORAGE_ERRORS + (ValueError,):
            return _error(
                tool, "unavailable", "The run record or its pinned reference could not be read."
            )

    def get_regulatory_reference(self, regime: Regime, citation: str) -> Passage | ToolError:
        """Look up verbatim text from a licensed source installed by the operator."""
        tool = "get_regulatory_reference"
        try:
            instrument, anchor = normalize_citation(regime, citation)
        except ValueError as exc:
            return _error(tool, "invalid_argument", str(exc))
        try:
            candidates = [
                entry
                for entry in regulatory_entries(self.settings.regulatory_corpus)
                if entry.active
                and entry.passage.regime == regime
                and entry.passage.anchor == anchor
                and (instrument is None or entry.instrument == instrument)
            ]
        except _CORPUS_ERRORS:
            return _error(
                tool,
                "unavailable",
                "The licensed regulatory corpus is unreadable.",
                _REGULATORY_HELP,
            )
        if instrument is None:
            delegated = [entry for entry in candidates if entry.instrument == "2015-35"]
            candidates = delegated or candidates
        if len(candidates) == 1:
            return candidates[0].passage
        if candidates:
            return _error(
                tool,
                "unavailable",
                "The citation matches multiple extracts or editions.",
                "Configure a corpus with one applicable edition per cited provision.",
            )
        return _error(
            tool, "not_found", "The licensed corpus has no matching provision.", _REGULATORY_HELP
        )

    def get_governance_record(
        self, subject: str, as_of: date
    ) -> list[GovernanceRecord] | ToolError:
        """Return governance records in force for a subject at the requested date."""
        tool = "get_governance_record"
        subject = subject.strip().casefold()
        if not subject:
            return _error(tool, "invalid_argument", "Supply a governance subject.")
        try:
            return sorted(
                (
                    item.record
                    for item in governance_entries(self.settings, self.principal)
                    if item.in_force(as_of)
                    and subject
                    in {value.casefold() for value in (item.record.subject, *item.aliases)}
                ),
                key=lambda item: (item.effective_from, item.record_id),
            )
        except _CORPUS_ERRORS:
            return _error(tool, "unavailable", "The configured governance store is unreadable.")
