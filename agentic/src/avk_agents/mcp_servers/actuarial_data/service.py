"""Entitlement-checked read-only data tools (plan sections 3, 5, 6.2, 7, 9 and 15)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from datetime import date
from functools import wraps
from typing import Any, Literal
from unicodedata import normalize

import duckdb
import polars as pl
from avk.api import currency_of, with_column_names

from avk_agents.analytics.tolerance import allowed, scale_of
from avk_agents.catalog.assumption_registry import AssumptionRegistry, RegisteredSet
from avk_agents.catalog.duckdb_catalog import Catalog, CatalogError
from avk_agents.catalog.evidence_cache import EvidenceCache
from avk_agents.catalog.measures import Resolver
from avk_agents.catalog.run_store import AnyRunRef, RunStore, RunStoreError, file_sha256
from avk_agents.catalog.stores import open_catalog
from avk_agents.config import Settings
from avk_agents.governance.redaction import (
    contains_private_data,
    contains_private_text,
    denied_field,
    redact,
)
from avk_agents.schemas.data import IdentityResult, Waterfall
from avk_agents.schemas.names import column_name
from avk_agents.schemas.provenance import EvidenceItem, InputDigest, RunRef, SavedRunRef
from avk_agents.schemas.tools import (
    AnalyticResult,
    AnalyticTablePreview,
    AssumptionDiff,
    AssumptionSetRef,
    AssumptionTable,
    AttributionResult,
    ColumnInfo,
    ComparisonResult,
    ComparisonRow,
    Contribution,
    ErrorCode,
    ParityVerdict,
    Principal,
    QueryResult,
    RunDescription,
    TableInfo,
    ToolError,
)
from avk_agents.semantic.classes import column_class
from avk_agents.semantic.registry import Measure, capabilities, load

from . import movement, sql_guard
from .analytic_runner import dispatch, values
from .evidence import make_evidence, stamp, table_source, tool_version
from .measure_reader import MeasureReader

_RUN_ID = re.compile(r"run_[0-9a-f]{16}")
_DIMENSIONS = {
    "variant": ("variant", "variant_id", "variant_code", "product variant"),
    "variant_id": ("variant_id", "variant", "variant_code", "product variant"),
    "portfolio": ("portfolio", "portfolio_id"),
    "cohort": ("cohort", "cohort_id", "issue cohort"),
    "fund_type": ("fund_type", "fund type"),
    "channel": ("channel", "distribution_channel", "distribution channel"),
}


class Rejected(ValueError):
    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code


def _boundary[**P, R](function: Callable[P, R | ToolError]) -> Callable[P, R | ToolError]:
    @wraps(function)
    def call(*args: P.args, **kwargs: P.kwargs) -> R | ToolError:
        retryable = False
        code: ErrorCode
        try:
            return function(*args, **kwargs)
        except Rejected as err:
            code, message = err.code, str(err)
        except sql_guard.SQLRefused as err:
            code, message = "sql_refused", str(err)
        except sql_guard.SQLTimeout as err:
            code, message, retryable = "timeout", str(err), True
        except (KeyError, RunStoreError, FileNotFoundError):
            code, message = "not_found", "The requested run, table or evidence was not found"
        except (ValueError, TypeError, IndexError, ArithmeticError):
            code, message = "invalid_argument", "The arguments or source data do not fit this tool"
        except (CatalogError, duckdb.Error, pl.exceptions.PolarsError, OSError):
            code, message = "unavailable", "The catalogue or stored evidence could not be read"
        return ToolError(
            code=code, message=message, retryable=retryable, tool=tool_version(function.__name__)
        )

    return call


def _step_values(a: EvidenceItem, b: EvidenceItem, difference: EvidenceItem) -> ParityVerdict:
    measure = a.measure or ""

    definition = load().measures.get(measure)
    column = (definition.column if definition else None) or measure
    tolerance = column_class(column)
    reference, candidate, changes = values(a), values(b), values(difference)
    scale = scale_of(x for x in reference if x is not None)
    verdict: Literal["identical", "within_tolerance", "different"] = "identical"
    maximum = limit = 0.0
    for old, new, change in zip(reference, candidate, changes, strict=True):
        if old is None or new is None:
            if old is not new:
                verdict = "different"
            continue
        assert change is not None
        room = allowed(
            tolerance,
            old,
            scale,
            monetary=a.unit == "currency",
            change_pct=column.lower().endswith("_change_pct"),
        )
        maximum, limit = max(maximum, abs(change)), max(limit, room)
        if abs(change) > room:
            verdict = "different"
        elif change and verdict == "identical":
            verdict = "within_tolerance"
    return ParityVerdict(
        verdict=verdict, tolerance_class=tolerance, max_abs_diff=maximum, allowed=limit
    )


def _comparison_notes(a: AnyRunRef, b: AnyRunRef) -> tuple[str, ...]:
    if not isinstance(a, RunRef) or not isinstance(b, RunRef):
        return ("Saved references do not establish engine build, kernel or template lineage.",)
    notes = []
    if a.engine_build != b.engine_build:
        notes.append("Engine builds differ.")
    if not a.kernel_identities or a.kernel_identities != b.kernel_identities:
        notes.append("Kernel identities differ or are unavailable.")
    if a.run_type != b.run_type or a.products != b.products:
        notes.append("Run types or product scope differ.")
    if not a.template_lineage or not b.template_lineage:
        notes.append("Template lineage is unavailable.")
    elif a.template_lineage != b.template_lineage:
        notes.append("Template lineages differ.")
    return tuple(notes)


class ActuarialDataService:
    """Plain service implementing the fourteen tools in interfaces section 4.1."""

    def __init__(
        self,
        settings: Settings,
        principal: Principal,
        *,
        store: RunStore | None = None,
        catalog: Catalog | None = None,
        resolver: Resolver | None = None,
        cache: EvidenceCache | None = None,
        assumptions: AssumptionRegistry | None = None,
        enforce_run_entitlements: bool = False,
    ) -> None:
        self.principal = principal
        # HTTP deployments (WP19): the principal comes from a token; whole-run results are
        # withheld from a caller restricted to legal entities (runs carry no entity coverage).
        self.enforce_run_entitlements = enforce_run_entitlements
        # WP22: without an injected store, the factory's (a bucket mirror when configured).
        self.catalog = catalog or (
            resolver.catalog
            if resolver
            else (Catalog(store) if store is not None else open_catalog(settings))
        )
        self.store = self.catalog.store
        self.resolver = resolver or Resolver(self.catalog)
        self.reader = MeasureReader(self.catalog, computed_at=self.resolver.computed_at)
        self.cache = cache or EvidenceCache(settings.home)
        self.assumptions = assumptions or AssumptionRegistry(settings.approval_register)

    def _visible(self, products: Sequence[str]) -> bool:
        # The stored tables and assumption snapshots have no verified legal-entity coverage.
        return (
            bool(products)
            and all(self.principal.may_see(p) for p in products)
            and (not self.enforce_run_entitlements or self.principal.legal_entities is None)
        )

    def _run(self, run_id: str) -> AnyRunRef:
        if not _RUN_ID.fullmatch(run_id):
            raise KeyError("Unknown run")
        self.catalog.ensure(run_id)  # WP22: a run stored by another replica is fetched first
        ref = self.store.ref(run_id)
        if not self._visible(ref.products):
            raise Rejected("not_entitled", "The run is outside your product entitlements")
        return ref

    def _measure(self, run: AnyRunRef, key: str) -> tuple[Measure, list[str]]:
        try:
            measure = self.resolver.layer.measure(key)
        except KeyError:
            raise Rejected("not_found", "Unknown semantic measure") from None
        products = [p for p in run.products if measure.applies_to(p)]
        if not products or run.run_type not in measure.run_types:
            raise Rejected("capability", "The measure is unavailable in this run")
        return measure, products

    def _scope(self, run: AnyRunRef, key: str) -> tuple[Measure, str]:
        measure, products = self._measure(run, key)
        if len(products) != 1:
            raise Rejected("capability", "The measure does not resolve to one product in this run")
        return measure, products[0]

    def _safe(self, item: EvidenceItem, tool: str) -> EvidenceItem:
        if contains_private_data(item.filters):
            raise Rejected("guardrail", "The result contains a private field or value")
        return self.cache.put(stamp(item, tool))

    def _allowed_input(self, evidence_id: str) -> EvidenceItem:
        item = self.cache.get(evidence_id)
        if item is None:
            raise KeyError("Unknown evidence")
        for run_id in item.provenance.run_ids:
            self._run(run_id)
        if not item.provenance.run_ids and (
            self.principal.products is not None
            or (self.enforce_run_entitlements and self.principal.legal_entities is not None)
        ):
            raise Rejected("not_entitled", "The evidence has no entitled source run")
        return item

    @_boundary
    def list_runs(
        self,
        product: str | None = None,
        run_type: str | None = None,
        valuation_date_from: date | None = None,
        valuation_date_to: date | None = None,
        template_id: str | None = None,
        kind: Literal["engine_run", "saved_reference"] | None = None,
        limit: int = 50,
        run_id: str | None = None,
    ) -> list[RunRef | SavedRunRef] | ToolError:
        """List runs covered by the caller's entitlements, optionally matching one exact id."""
        if limit < 0 or (
            valuation_date_from and valuation_date_to and valuation_date_from > valuation_date_to
        ):
            raise Rejected("invalid_argument", "Set a nonnegative limit and an ordered date range")
        if run_id is None:
            candidates = self.store.run_ids()
        elif _RUN_ID.fullmatch(run_id) and self.store.exists(run_id):
            candidates = [run_id]
        else:
            return []
        refs = []
        for key in candidates:
            ref = self.store.ref(key)
            if not self._visible(ref.products) or (product and product not in ref.products):
                continue
            if run_type and ref.run_type != run_type:
                continue
            saved = isinstance(ref, SavedRunRef)
            if kind and kind != ("saved_reference" if saved else "engine_run"):
                continue
            if isinstance(ref, SavedRunRef):
                if valuation_date_from or valuation_date_to or template_id:
                    continue
            elif (
                (valuation_date_from and ref.valuation_date < valuation_date_from)
                or (valuation_date_to and ref.valuation_date > valuation_date_to)
                or (template_id and ref.template_id != template_id)
            ):
                continue
            if isinstance(ref, RunRef) and contains_private_text(ref.purpose):
                ref = ref.model_copy(update={"purpose": redact(ref.purpose)})
            refs.append(ref)
        refs.sort(
            key=lambda r: (r.created_at.isoformat() if isinstance(r, RunRef) else "", r.run_id),
            reverse=True,
        )
        return refs[:limit]

    @_boundary
    def describe_run(self, run_id: str) -> RunDescription | ToolError:
        """Describe the output tables, semantic columns and public run settings."""
        ref = self._run(run_id)
        tables = []
        for table in self.store.files(run_id).tables:
            if not _public_table(table.name):
                continue
            # In the order of `table.columns`, whatever spelling the file was written with.
            stored = pl.read_parquet_schema(self.store.run_dir(run_id) / table.parquet)
            schema = {column_name(name): dtype for name, dtype in stored.items()}
            columns = []
            for col in table.columns:
                if denied_field(col):
                    continue
                measures = [
                    m
                    for m in self.resolver.layer.measures.values()
                    if col in m.columns()
                    and ref.run_type in m.run_types
                    and any(m.applies_to(p) for p in ref.products)
                ]
                columns.append(
                    ColumnInfo(
                        name=col,
                        dtype=str(schema[col]),
                        tolerance_class=table.classes[col],
                        unit=measures[0].unit if measures else None,
                        sign_convention=measures[0].sign if measures else None,
                        measures=tuple(m.key for m in measures),
                    )
                )
            tables.append(
                TableInfo(
                    name=table.name,
                    view=table.view,
                    rows=table.rows,
                    sha256=table.parquet_sha256,
                    columns=tuple(columns),
                )
            )
        record = self.store.run_dir(run_id) / "original" / "run_record.json"
        settings: Any = {}
        currencies: dict[str, dict[str, str | None]] = {}
        if record.is_file():
            recorded = json.loads(record.read_bytes())
            own = (recorded.get("scope") or {}).get("case_inputs") or {}
            currencies = {
                case: {p: currency_of(recorded, p, case) for p in ref.products}
                for case in ("Base", *own)
            }
            raw = recorded.get("settings", {})
            keys = {
                "Valuation_Date",
                "Run_Type",
                "Products_to_run",
                "Projection_Months",
                "Batch_Size",
                "Output_seriatim_cf_flag",
                "IFRS17",
            }
            settings = redact({key: value for key, value in raw.items() if key in keys})
        return RunDescription(
            run_id=run_id,
            kind="saved_reference" if isinstance(ref, SavedRunRef) else "engine_run",
            run_type=ref.run_type,
            products=ref.products,
            valuation_date=ref.valuation_date if isinstance(ref, RunRef) else None,
            status=ref.status if isinstance(ref, RunRef) else "saved",
            tables=tuple(tables),
            settings=settings,
            currencies=currencies,
        )

    @_boundary
    def list_measures(self, product: str | None = None) -> list[dict[str, Any]] | ToolError:
        """List registered semantic measures by entitled product."""
        return [
            {
                "key": m.key,
                "product": p,
                "label": m.label,
                "table": m.table,
                "column": m.column,
                "unit": m.unit,
                "sign": m.sign,
                "step": m.step,
                "doc": m.doc,
                "description": m.note or m.label,
            }
            for p in sorted(capabilities().products)
            if self.principal.may_see(p) and (product is None or product == p)
            for m in self.resolver.layer.measures.values()
            if m.applies_to(p)
        ]

    def _read(
        self,
        ref: AnyRunRef,
        measure: str,
        group_by: Sequence[str] = (),
        filters: dict[str, str] | None = None,
        case: str = "Base",
        scenario: str | None = None,
        step: int | None = None,
    ) -> list[EvidenceItem]:
        definition, products = self._measure(ref, measure)
        if contains_private_data(filters) or any(
            contains_private_text(name) for name in (*group_by, case, scenario or "")
        ):
            raise Rejected("guardrail", "The selection contains a private field or value")
        selection = dict(filters or {})
        selected_product = selection.pop("Product", None)
        rows = {product: product for product in sorted(products)}
        if ref.run_type == "USAnnuityReserves" and len(products) > 1:
            # VM-22 can publish one amount for the combined portfolio.
            rows[" + ".join(rows)] = next(iter(rows))
        if selected_product is not None:
            if selected_product not in rows:
                raise Rejected("capability", "The measure is unavailable for the selected product")
            rows = {selected_product: rows[selected_product]}
        if (
            measure == "us.net_premium_reserve"
            and "US_UNIVERSAL_LIFE" in rows
            and step not in (None, 0)
        ):
            raise Rejected(
                "capability", "The net premium reserve is worked out at the valuation date only."
            )
        if len(set(group_by)) != len(group_by):
            raise Rejected("invalid_argument", "Group by distinct columns")
        grouping = tuple(name for name in group_by if name != "Product")
        result = []
        for row_product, product in rows.items():
            for item in self.reader.read(
                ref.run_id,
                definition,
                product,
                group_by=grouping,
                filters=selection,
                case=case,
                scenario=scenario,
                step=step,
                row_product=row_product if row_product != product else None,
            ):
                if "Product" in group_by:
                    item = item.model_copy(
                        update={"filters": {**item.filters, "Product": row_product}}
                    )
                result.append(self._safe(item, "get_measure"))
        return result

    @_boundary
    def get_measure(
        self,
        run_id: str,
        measure: str,
        group_by: list[str] | None = None,
        filters: dict[str, str] | None = None,
        case: str = "Base",
        scenario: str | None = None,
        step: int | None = None,
    ) -> list[EvidenceItem] | ToolError:
        """Read the semantic measure with optional case, scenario, step, filters and grouping."""
        return self._read(self._run(run_id), measure, group_by or (), filters, case, scenario, step)

    @_boundary
    def compare_runs(
        self,
        run_a: str,
        run_b: str,
        measures: list[str],
        group_by: list[str] | None = None,
    ) -> ComparisonResult | ToolError:
        """Calculate deltas through analytics and apply the engine parity class to each row."""
        a, b = self._run(run_a), self._run(run_b)
        notes = _comparison_notes(a, b)
        keys = group_by or []

        def indexed(ref: AnyRunRef, measure: str) -> dict[tuple[str, ...], EvidenceItem]:
            return {
                (item.filters["product"], *(item.filters[k] for k in keys)): item
                for item in self._read(ref, measure, keys)
            }

        rows = []
        for measure in measures:
            left, right = indexed(a, measure), indexed(b, measure)
            if left.keys() != right.keys():
                raise Rejected(
                    "invalid_argument", "Compared measures must have matching group keys"
                )
            for key in sorted(left):
                old, new = left[key], right[key]
                (change,) = dispatch(
                    "attribution.delta", [old, new], {}, self.cache, tool="compare_runs"
                )
                rows.append(
                    ComparisonRow(
                        measure=measure,
                        keys={
                            **({"Product": key[0]} if len(a.products) > 1 else {}),
                            **dict(zip(keys, key[1:], strict=True)),
                        },
                        a=old,
                        b=new,
                        delta=change,
                        parity=_step_values(old, new, change),
                    )
                )
        return ComparisonResult(
            run_a=run_a,
            run_b=run_b,
            comparable=not notes,
            comparability_notes=notes,
            rows=tuple(rows),
        )

    @_boundary
    def get_rollforward(
        self,
        run_id: str,
        balance: str,
        group_by: list[str] | None = None,
    ) -> Waterfall | ToolError:
        """Read and check the IFRS 17 bridge for the requested balance."""
        self._run(run_id)
        result = self.resolver.get_rollforward(
            run_id, balance, ["Product"] if group_by is None else group_by
        )
        if any(contains_private_data(group.keys) for group in result.groups):
            raise Rejected("guardrail", "The result contains a private group value")
        return result.model_copy(
            update={"steps": tuple(self._safe(item, "get_rollforward") for item in result.steps)}
        )

    @_boundary
    def check_identity(self, run_id: str, measure: str) -> IdentityResult | ToolError:
        """Test the registered identity under its value tolerance."""
        _, product = self._scope(self._run(run_id), measure)
        result = self.resolver.check_identity(run_id, measure, product=product)
        return result.model_copy(
            update={
                "total": self._safe(result.total, "check_identity"),
                "components": tuple(self._safe(i, "check_identity") for i in result.components),
                "subtracted": tuple(self._safe(i, "check_identity") for i in result.subtracted),
            }
        )

    def _policy_rows(
        self,
        ref: AnyRunRef,
        product: str,
        measure: Measure,
        dimension: str,
        step: int,
        min_cell: int,
    ) -> tuple[pl.DataFrame, list[InputDigest]]:
        names = _DIMENSIONS.get(dimension.lower())
        if not names:
            raise Rejected("invalid_argument", "Select a registered attribution dimension")
        if ref.run_type == "StressCapital":
            table_name = f"{product}_StressCapital_seriatim_output"
        else:
            table_name = f"{product}_Base_seriatim_output"
        table = self.store.table(ref.run_id, table_name)
        if measure.column not in table.columns or movement.POLICY not in table.columns:
            raise Rejected("capability", "This measure has no corresponding seriatim amount")
        source = table_source(ref.run_id, table)
        path = self.store.root / source.path
        if file_sha256(path) != source.sha256:
            raise Rejected("unavailable", "The stored seriatim source changed")
        frame = with_column_names(pl.read_parquet(path))
        if "Scenario" in frame.columns:
            raise Rejected("capability", "Attribution needs a single-scenario run")
        if "Projection_Step" in frame.columns:
            frame = frame.filter(pl.col("Projection_Step").cast(pl.Int64) == step)
        if frame[movement.POLICY].drop_nulls().n_unique() < min_cell:
            raise Rejected("guardrail", "Attribution is unavailable")
        columns = {c.lower(): c for c in frame.columns}
        dim = next((columns[k] for k in names if k in columns), None)
        sources = [source]
        if dim is None and isinstance(ref, RunRef):
            data = self._policy_dimension(ref, names, frame[movement.POLICY])
            if data is not None:
                mapping, digest = data
                frame = frame.join(mapping, on=movement.POLICY, how="left", validate="1:1")
                sources.append(digest)
                dim = movement.DIMENSION
        if dim is None:
            raise Rejected("capability", "The dimension is unavailable in the captured policy data")
        return frame.select(
            pl.col(movement.POLICY).cast(pl.String),
            pl.col(dim).alias(movement.DIMENSION),
            pl.col(measure.column).cast(pl.Float64).alias(movement.AMOUNT),
        ), sources

    def _policy_dimension(
        self,
        ref: RunRef,
        names: Sequence[str],
        ids: pl.Series,
    ) -> tuple[pl.DataFrame, InputDigest] | None:
        policy_names = {"policy_number", "policy number", "policy id"}
        for digest in ref.inputs:
            path = self.store.root / digest.path
            if (
                not digest.logical_name
                or not digest.sha256
                or path.suffix.lower() not in {".csv", ".parquet"}
            ):
                continue
            scan = (
                pl.scan_csv(path, infer_schema=False)
                if path.suffix.lower() == ".csv"
                else pl.scan_parquet(path)
            )
            columns = {name.lower(): name for name in scan.collect_schema().names()}
            policy = next((columns[key] for key in sorted(policy_names) if key in columns), None)
            dim = next((columns[key] for key in names if key in columns), None)
            if not policy or not dim:
                continue
            if file_sha256(path) != digest.sha256:
                raise Rejected("unavailable", "A captured policy table changed")
            mapping = scan.select(
                pl.col(policy).cast(pl.String).alias(movement.POLICY),
                pl.col(dim).alias(movement.DIMENSION),
            ).collect()
            if set(ids.to_list()) <= set(mapping[movement.POLICY].to_list()):
                return mapping, digest
        return None

    @_boundary
    def attribute_movement(
        self,
        run_a: str,
        run_b: str,
        measure: str,
        dimension: str,
        top_n: int = 10,
        min_cell: int = 10,
    ) -> AttributionResult | ToolError:
        """Attribute a same-step aggregate movement after reconciling both seriatim books."""
        try:
            a, b = self._run(run_a), self._run(run_b)
        except Rejected:
            raise KeyError("Unknown run") from None
        if top_n < 1 or min_cell < 10:
            raise Rejected(
                "guardrail", "Request at least one contribution and at least ten policies per cell"
            )
        definition, product = self._scope(a, measure)
        _, product_b = self._scope(b, measure)
        if (
            definition.kind != "column"
            or definition.unit != "currency"
            or product != product_b
            or a.run_type != b.run_type
        ):
            raise Rejected(
                "capability", "Attribution requires matching runs and an additive currency measure"
            )
        capability = capabilities().product(product)
        step = (
            capability.capital_step if a.run_type == "StressCapital" else capability.seriatim_step
        )
        if step is None:
            raise Rejected("capability", "The seriatim step is unavailable")
        left, sources_a = self._policy_rows(a, product, definition, dimension, step, min_cell)
        right, sources_b = self._policy_rows(b, product, definition, dimension, step, min_cell)
        (aggregate_a,), (aggregate_b,) = (
            self._read(a, measure, step=step),
            self._read(b, measure, step=step),
        )
        (total,) = dispatch(
            "attribution.delta",
            [aggregate_a, aggregate_b],
            {},
            self.cache,
            tool="attribute_movement",
        )
        if aggregate_a.value is None or aggregate_b.value is None:
            raise Rejected("capability", "No aggregate amount was reported at the seriatim step")
        result = movement.attribute(
            left, right, aggregate_a.value, aggregate_b.value, top_n=top_n, min_cell=min_cell
        )

        def item(label: str, value: float, **selection: Any) -> EvidenceItem:
            return self.cache.put(
                make_evidence(
                    "attribute_movement",
                    label,
                    value=value,
                    unit=total.unit,
                    measure=measure,
                    source=total,
                    filters=(
                        {**total.filters, "attribution_cell": selection["output"]}
                        if selection.get("output") in {"other_attributable", "suppressed"}
                        else None
                    ),
                    runs=(run_a, run_b),
                    sources=(
                        *aggregate_a.provenance.source_files,
                        *aggregate_b.provenance.source_files,
                        *sources_a,
                        *sources_b,
                    ),
                    function=f"{movement.__name__}.attribute",
                    arguments={
                        "run_a": run_a,
                        "run_b": run_b,
                        "measure": measure,
                        "dimension": dimension,
                        "step": step,
                        "top_n": top_n,
                        "min_cell": min_cell,
                        **selection,
                    },
                )
            )

        if any(contains_private_text(cell.key) for cell in result.cells):
            raise Rejected("guardrail", "An attribution dimension contains private values")
        contributions = tuple(
            Contribution(
                key=cell.key,
                status=cell.status,
                policies=cell.policies,
                rank=cell.rank,
                contribution=item(
                    f"{cell.key} ({cell.status})", cell.movement, key=cell.key, status=cell.status
                ),
            )
            for cell in result.cells
        )
        return AttributionResult(
            run_a=run_a,
            run_b=run_b,
            measure=measure,
            dimension=dimension,
            total=total,
            seriatim_reconciles=result.reconciles,
            contributions=contributions,
            unexplained=item("Unresolved movement", result.unexplained, output="unexplained"),
            aggregate_a=aggregate_a,
            aggregate_b=aggregate_b,
            other_attributable=(
                item(
                    "Other attributable movement",
                    result.other_attributable,
                    output="other_attributable",
                )
                if result.other_attributable is not None
                else None
            ),
            other_groups=result.other_groups,
            other_policies=result.other_policies,
            suppressed=(
                item("Suppressed movement", result.suppressed, output="suppressed")
                if result.suppressed is not None
                else None
            ),
            suppressed_policies=result.suppressed_policies,
            closes=result.closes,
        )

    def _assumption_set(self, set_id: str) -> RegisteredSet:
        entry = self.assumptions.get(set_id)
        if not self._visible(entry.products):
            raise Rejected(
                "not_entitled", "The assumption set is outside your product entitlements"
            )
        return entry

    @_boundary
    def list_assumption_sets(
        self, product: str | None = None
    ) -> list[AssumptionSetRef] | ToolError:
        """List assumption versions and their AVK approval status."""
        return [
            self.assumptions.reference(entry)
            for entry in self.assumptions.entries()
            if self._visible(entry.products) and (product is None or product in entry.products)
        ]

    @_boundary
    def diff_assumptions(
        self,
        set_a: str,
        set_b: str,
        logical_names: list[str] | None = None,
    ) -> AssumptionDiff | ToolError:
        """Compare registered table digests and numeric movements by axis."""
        return self.assumptions.diff_assumptions(
            self._assumption_set(set_a), self._assumption_set(set_b), logical_names
        )

    @_boundary
    def get_assumption_table(
        self,
        assumption_set_id: str,
        logical_name: str,
        filters: dict[str, Any] | None = None,
        max_rows: int = 200,
    ) -> AssumptionTable | ToolError:
        """Read a bounded preview from an immutable assumption snapshot."""
        entry = self._assumption_set(assumption_set_id)
        if not 1 <= max_rows <= sql_guard.PREVIEW_ROWS:
            raise Rejected("guardrail", "The preview must contain from one to 200 rows")
        result = self.assumptions.get_assumption_table(entry, logical_name, filters or {}, max_rows)
        if contains_private_data(result.rows):
            raise Rejected("guardrail", "The assumption table contains private values")
        return result

    @_boundary
    def run_analytic(
        self,
        function: str,
        evidence_ids: list[str],
        params: dict[str, Any] | None = None,
    ) -> AnalyticResult | ToolError:
        """Run a deterministic analytic on previously issued evidence IDs."""
        parents = [self._allowed_input(evidence_id) for evidence_id in evidence_ids]
        if contains_private_data(params):
            raise Rejected("guardrail", "Analytic parameters contain private data")
        details: dict[str, Any] = {}
        evidence = dispatch(function, parents, params or {}, self.cache, details=details)
        tables = []
        for item in evidence:
            if item.shape == "table":
                frame = self.cache.read_table(item)
                tables.append(
                    AnalyticTablePreview(
                        evidence_id=item.evidence_id,
                        columns=tuple(frame.columns),
                        rows=tuple(frame.head(sql_guard.PREVIEW_ROWS).iter_rows()),
                        truncated=frame.height > sql_guard.PREVIEW_ROWS,
                    )
                )
        return AnalyticResult(
            function=function,
            evidence=evidence,
            parents=tuple(evidence_ids),
            tables=tuple(tables),
            **details,
        )

    @_boundary
    def get_evidence(self, evidence_id: str) -> EvidenceItem | ToolError:
        """Return previously issued evidence if all its runs are still entitled."""
        return self._allowed_input(evidence_id)

    @_boundary
    def query_sql(
        self,
        sql: str,
        run_ids: list[str],
        purpose: str,
        max_rows: int = 200,
    ) -> QueryResult | ToolError:
        """Execute a bounded SELECT over entitled aggregate outputs and persist the full result."""
        for run_id in run_ids:
            self._run(run_id)
        if not purpose.strip() or contains_private_text(purpose):
            raise Rejected("invalid_argument", "Supply a query purpose without policy identifiers")
        if not 1 <= max_rows <= sql_guard.PREVIEW_ROWS:
            raise Rejected("guardrail", "The preview must contain from one to 200 rows")
        sources = {
            table.view: (run_id, table)
            for run_id in set(run_ids)
            for table in self.store.files(run_id).tables
            if _public_table(table.name)
            and not any(denied_field(normalize("NFKC", column)) for column in table.columns)
        }
        executed, referenced = sql_guard.guard(sql, sources.keys())
        frame = sql_guard.execute(self.catalog, executed)
        if any(denied_field(name) for name in frame.columns) or any(
            contains_private_data(row) for row in frame.iter_rows()
        ):
            raise Rejected("guardrail", "The SQL result contains private fields or values")
        evidence = self.cache.put(
            make_evidence(
                "query_sql",
                purpose,
                sql=executed,
                unit="count",
                table_ref=self.cache.write_table(frame),
                runs=(sources[name][0] for name in referenced),
                sources=(table_source(*sources[name]) for name in referenced),
                arguments={"purpose": purpose},
            )
        )
        assert evidence.provenance.query_sha256 is not None
        return QueryResult(
            sql=executed,
            query_sha256=evidence.provenance.query_sha256,
            columns=tuple(frame.columns),
            rows=tuple(frame.head(max_rows).iter_rows()),
            row_count=frame.height,
            truncated=frame.height > max_rows,
            evidence=evidence,
        )


def _public_table(name: str) -> bool:
    stem = name.rsplit("/", 1)[-1].lower()
    return stem.endswith(("_aggregate_output", "_group_output", "_scenario_summary")) or stem in {
        "cases_impact",
        "ifrs17_rollforward",
        "technical_provisions",
        "technical_provisions_capital",
        "technical_provisions_diversification",
        "us_reserves",
    }
