"""Semantic measures resolved against catalogued runs (the M0 core of actuarial-data-mcp).

`get_measure` turns a semantic key into a sealed evidence item; `get_rollforward` checks an
IFRS 17 bridge; `check_identity` checks a measure's additive identity. Every number is read
through a read-only catalogue connection by SQL recorded in its provenance, and every total is
an exactly rounded `math.fsum` in Python rather than a SQL SUM (gap G12).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from avk_agents.analytics.evidence import derive, package_version
from avk_agents.analytics.identities import check_sum
from avk_agents.analytics.waterfall import check_rollforward
from avk_agents.catalog.duckdb_catalog import Catalog
from avk_agents.schemas.catalog import StoredTable
from avk_agents.schemas.data import BridgeStep, IdentityResult, Waterfall, WaterfallGroup
from avk_agents.schemas.provenance import (
    EvidenceItem,
    InputDigest,
    Provenance,
    result_sha256,
    seal,
    sha256_hex,
    unsealed_id,
)
from avk_agents.semantic.registry import Measure, capabilities, load

STEP = "Projection_Step"


class MeasureError(ValueError):
    pass


@dataclass(frozen=True)
class DerivedRule:
    parameters: tuple[str, ...]  # analytic keyword for each input measure, in order
    select: str | None  # result field that becomes the evidence value (None: the result)
    # The keyword that takes every input after `parameters` as one sequence (WP17: the module
    # capitals of `crossbasis.diversification`). With it, each named input is passed as a
    # scalar item, not wrapped in a one-element series.
    rest: str | None = None


DERIVED = {
    "floors.bite": DerivedRule(parameters=("held", "unfloored"), select="bite"),
    "crossbasis.diversification": DerivedRule(
        parameters=("combined",), select=None, rest="modules"
    ),
}


def _identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _tool(name: str) -> str:
    return f"avk_agents.catalog/{name}@{package_version()}"


def _source(run_id: str, table: StoredTable) -> InputDigest:
    return InputDigest(
        logical_name=table.name,
        path=f"runs/{run_id}/{table.parquet}",
        sha256=table.parquet_sha256,
    )


def _float(value: Any, where: str) -> float:
    if value is None or not isinstance(value, (int, float)) or isinstance(value, bool):
        raise MeasureError(f"{where}: expected a number, found {value!r}")
    return float(value)


class Resolver:
    """Measures of the runs in one catalogue."""

    def __init__(self, catalog: Catalog, *, computed_at: datetime | None = None) -> None:
        self.catalog = catalog
        self.store = catalog.store
        self.layer = load()
        self.computed_at = computed_at  # fixed in tests; otherwise the time of each call

    # Resolution helpers ----------------------------------------------------------------

    def _now(self) -> datetime:
        return self.computed_at or datetime.now(UTC)

    def _product(self, run_id: str, product: str | None) -> str:
        products = self.store.ref(run_id).products
        if product is None:
            if len(products) != 1:
                raise MeasureError(f"run {run_id} has products {products}; name one")
            return products[0]
        if product not in products:
            raise MeasureError(f"run {run_id} did not run {product}")
        return product

    def _check(self, run_id: str, measure: Measure, product: str) -> None:
        if not measure.applies_to(product):
            raise MeasureError(f"{measure.key} is not defined for {product}")
        run_type = self.store.ref(run_id).run_type
        if run_type not in measure.run_types:
            raise MeasureError(f"{measure.key} is not reported by a {run_type} run")

    def _step(self, measure: Measure, product: str) -> int | None:
        if measure.step == "capital_step":
            return capabilities().product(product).capital_step
        return measure.step

    def _table(
        self, run_id: str, measure: Measure, product: str, case: str, folder: str | None
    ) -> StoredTable:
        assert measure.table is not None
        name = measure.table.format(product=product, case=case)
        folder = folder if folder is not None else (None if case == "Base" else case)
        return self.store.table(run_id, f"{folder}/{name}" if folder else name)

    def _select(self, sql: str) -> list[tuple[Any, ...]]:
        frame = self.catalog.query(sql)
        return list(frame.iter_rows())

    def _item(
        self,
        *,
        run_id: str,
        measure: Measure,
        label: str,
        key: str,
        sign: str,
        step: int | None,
        filters: dict[str, str],
        table: StoredTable,
        sql: str,
        value: float | None = None,
        vector: tuple[float | None, ...] | None = None,
        tool: str = "get_measure",
    ) -> EvidenceItem:
        return seal(
            EvidenceItem(
                evidence_id=unsealed_id(),
                label=label,
                measure=key,
                basis=measure.basis,
                step=step,
                filters=filters,
                unit=measure.unit,
                sign_convention=sign,
                shape="vector" if vector is not None else "scalar",
                value=value,
                vector=vector,
                provenance=Provenance(
                    run_ids=(run_id,),
                    source_files=(_source(run_id, table),),
                    query_sql=sql,
                    query_sha256=sha256_hex(sql.encode("utf-8")),
                    tool=_tool(tool),
                    computed_at=self._now(),
                    result_sha256=result_sha256(value=value, vector=vector),
                ),
            )
        )

    # Measures --------------------------------------------------------------------------

    def get_measure(
        self,
        run_id: str,
        key: str,
        *,
        product: str | None = None,
        case: str = "Base",
        folder: str | None = None,
    ) -> EvidenceItem:
        """One measure of one product in one run, as a sealed evidence item.

        `case` selects a case's table (its sub-folder in the output); `folder` names another
        sub-folder, such as "Opening" in a roll-forward run.
        """
        measure = self.layer.measure(key)
        product = self._product(run_id, product)
        self._check(run_id, measure, product)
        if measure.kind == "bridge":
            raise MeasureError(f"{key} is a bridge; use get_rollforward")
        if measure.kind == "derived":
            return self._derived(run_id, measure, product, case, folder)
        assert measure.column is not None
        table = self._table(run_id, measure, product, case, folder)
        if measure.column not in table.columns:
            raise MeasureError(f"{table.name} has no column {measure.column}")
        view, column = _identifier(table.view), _identifier(measure.column)
        step = self._step(measure, product)
        selectors = dict(measure.selectors)
        if selectors.keys() - table.classes.keys():
            raise MeasureError(f"{table.name} is missing a selector column for {key}")
        filters = {
            "product": product,
            "case": case,
            **({"folder": folder} if folder else {}),
            **selectors,
        }
        label = f"{measure.label} ({product}, {case})"
        predicate = " AND ".join(
            f"{_identifier(name)} = {_literal(value)}" for name, value in selectors.items()
        )
        if STEP in table.columns:
            if step is not None:
                sql = (
                    f"SELECT {column} FROM {view} WHERE {_identifier(STEP)} = {_literal(str(step))}"
                )
                if predicate:
                    sql += f" AND {predicate}"
                rows = self._select(sql)
                if len(rows) != 1:
                    raise MeasureError(f"{table.name}: {len(rows)} rows at step {step}")
                value = _float(rows[0][0], f"{table.name}.{measure.column}")
                return self._item(
                    run_id=run_id,
                    measure=measure,
                    label=f"{label}, step {step}",
                    key=key,
                    sign=measure.sign,
                    step=step,
                    filters=filters,
                    table=table,
                    sql=sql,
                    value=value,
                )
            sql = f"SELECT {column} FROM {view}"
            if predicate:
                sql += f" WHERE {predicate}"
            sql += f" ORDER BY CAST({_identifier(STEP)} AS BIGINT)"
            vector = tuple(
                None if row[0] is None or math.isnan(row[0]) else float(row[0])
                for row in self._select(sql)
            )
            return self._item(
                run_id=run_id,
                measure=measure,
                label=f"{label}, by projection step",
                key=key,
                sign=measure.sign,
                step=None,
                filters=filters,
                table=table,
                sql=sql,
                vector=vector,
            )
        # A group table (no projection step): sum the product's rows exactly.
        if "Product" in table.columns:
            product_predicate = f"{_identifier('Product')} = {_literal(product)}"
            predicate = f"{product_predicate} AND {predicate}" if predicate else product_predicate
        where = f" WHERE {predicate}" if predicate else ""
        order = [c for c in table.columns if table.classes[c] in ("identifier", "text")]
        sql = f"SELECT {column} FROM {view}{where} ORDER BY " + ", ".join(
            _identifier(c) for c in order
        )
        values = [_float(row[0], f"{table.name}.{measure.column}") for row in self._select(sql)]
        if not values:
            raise MeasureError(f"{table.name} has no rows for {product}")
        return self._item(
            run_id=run_id,
            measure=measure,
            label=f"{label}, all groups",
            key=key,
            sign=measure.sign,
            step=None,
            filters=filters,
            table=table,
            sql=sql,
            value=math.fsum(values),
        )

    def _derived(
        self, run_id: str, measure: Measure, product: str, case: str, folder: str | None
    ) -> EvidenceItem:
        assert measure.function is not None
        rule = DERIVED.get(measure.function)
        named = len(rule.parameters) if rule is not None else 0
        if rule is None or (
            len(measure.inputs) <= named if rule.rest else len(measure.inputs) != named
        ):
            raise MeasureError(f"{measure.key}: no rule to derive {measure.function}")
        inputs = [
            self.get_measure(run_id, key, product=product, case=case, folder=folder)
            for key in measure.inputs
        ]
        step = inputs[0].step
        if any(item.step != step for item in inputs):
            raise MeasureError(f"{measure.key}: inputs are at different steps")
        arguments: dict[str, Any]
        if rule.rest is None:
            arguments = {name: [item] for name, item in zip(rule.parameters, inputs, strict=True)}
        else:
            arguments = dict(zip(rule.parameters, inputs[:named], strict=True))
            arguments[rule.rest] = inputs[named:]
        item, _ = derive(
            measure.function,
            arguments,
            label=f"{measure.label} ({product}, {case})" + (f", step {step}" if step else ""),
            unit=measure.unit,
            sign_convention=measure.sign,
            select=rule.select,
            measure=measure.key,
            basis=measure.basis,
            step=step,
            filters=dict(inputs[0].filters),
            computed_at=self._now(),
        )
        return item

    # Identities ------------------------------------------------------------------------

    def check_identity(
        self,
        run_id: str,
        key: str,
        *,
        product: str | None = None,
        case: str = "Base",
        folder: str | None = None,
    ) -> IdentityResult:
        """Whether a measure equals the sum of its `identity` measures less the sum of its
        `identity_subtract` measures (value class), e.g. the closing policy account equals the
        opening account plus deposits and credits less charges, withdrawals and exits."""
        measure = self.layer.measure(key)
        if not measure.identity:
            raise MeasureError(f"{key} has no identity")
        total = self.get_measure(run_id, key, product=product, case=case, folder=folder)

        def fetch(parts: tuple[str, ...]) -> tuple[EvidenceItem, ...]:
            return tuple(
                self.get_measure(run_id, part, product=product, case=case, folder=folder)
                for part in parts
            )

        components, subtracted = fetch(measure.identity), fetch(measure.identity_subtract)
        values = [
            *(_float(c.value, str(c.measure)) for c in components),
            *(-_float(c.value, str(c.measure)) for c in subtracted),
        ]
        check = check_sum(_float(total.value, key), values)
        return IdentityResult(
            run_id=run_id,
            measure=key,
            total=total,
            components=components,
            subtracted=subtracted,
            residual=check.residual,
            allowed=check.allowed,
            holds=check.holds,
        )

    # Roll-forward ----------------------------------------------------------------------

    def get_rollforward(
        self, run_id: str, balance: str, group_by: Sequence[str] = ("Product",)
    ) -> Waterfall:
        """The IFRS 17 bridge of one balance: opening + movements = closing, at value tolerance,
        for every group and every row, with the release movement checked against its sign.

        Movements are added as stored: the engine stores the release as a negative movement.
        """
        measure = next(
            (
                m
                for m in self.layer.measures.values()
                if m.kind == "bridge" and m.balance == balance
            ),
            None,
        )
        if measure is None:
            raise MeasureError(f"no bridge for balance {balance!r}")
        if self.store.ref(run_id).run_type not in measure.run_types:
            raise MeasureError(f"run {run_id} is not an IFRS 17 run")
        unknown = [key for key in group_by if key not in measure.group_keys]
        if unknown or len(set(group_by)) != len(group_by):
            raise MeasureError(f"group_by must be distinct keys from {measure.group_keys}")
        assert measure.table is not None and measure.release_sign and measure.movement_sign
        table = self.store.table(run_id, measure.table)
        columns = measure.columns()
        missing = [c for c in (*measure.group_keys, *columns) if c not in table.columns]
        if missing:
            raise MeasureError(f"{table.name} lacks {missing}")
        sql = (
            "SELECT "
            + ", ".join(_identifier(c) for c in (*measure.group_keys, *columns))
            + f" FROM {_identifier(table.view)} ORDER BY "
            + ", ".join(_identifier(c) for c in measure.group_keys)
        )
        rows = self._select(sql)
        if not rows:
            raise MeasureError(f"{table.name} has no rows")
        width = len(measure.group_keys)
        keys = [dict(zip(measure.group_keys, row[:width], strict=True)) for row in rows]
        values = [
            [_float(v, f"{table.name}.{columns[i]}") for i, v in enumerate(row[width:])]
            for row in rows
        ]
        names = measure.steps
        release = names.index("release") if "release" in names else None
        release_rule = self.layer.signs[measure.release_sign]
        violations = (
            0 if release is None else sum(not release_rule.admits(row[release]) for row in values)
        )
        row_checks = [
            check_rollforward(row[0], list(zip(names[1:-1], row[1:-1], strict=True)), row[-1])
            for row in values
        ]
        grouped: dict[tuple[str, ...], list[list[float]]] = {}
        for key, row in zip(keys, values, strict=True):
            grouped.setdefault(tuple(str(key[k]) for k in group_by), []).append(row)
        groups = []
        for group_key in sorted(grouped):
            members = grouped[group_key]
            sums = [math.fsum(row[i] for row in members) for i in range(len(names))]
            check = check_rollforward(
                sums[0], list(zip(names[1:-1], sums[1:-1], strict=True)), sums[-1]
            )
            groups.append(
                WaterfallGroup(
                    keys=dict(zip(group_by, group_key, strict=True)),
                    rows=len(members),
                    steps=tuple(
                        BridgeStep(name=n, value=v) for n, v in zip(names, sums, strict=True)
                    ),
                    residual=check.residual,
                    allowed=check.allowed,
                    closes=check.closes,
                )
            )
        totals = [math.fsum(row[i] for row in values) for i in range(len(names))]
        steps = tuple(
            self._item(
                run_id=run_id,
                measure=measure,
                label=f"{measure.label}: {name}, all groups",
                key=f"{measure.key}.{name}",
                sign=(
                    measure.sign
                    if name in ("opening", "closing")
                    else measure.release_sign
                    if name == "release"
                    else measure.movement_sign
                ),
                step=None,
                filters={"group_by": ",".join(group_by)},
                table=table,
                sql=sql,
                value=total,
                tool="get_rollforward",
            )
            for name, total in zip(names, totals, strict=True)
        )
        return Waterfall(
            run_id=run_id,
            measure=measure.key,
            balance=balance,
            group_by=tuple(group_by),
            steps=steps,
            groups=tuple(groups),
            closes=all(g.closes for g in groups) and all(c.closes for c in row_checks),
            max_residual=max(abs(g.residual) for g in groups),
            rows=len(rows),
            max_row_residual=max(abs(c.residual) for c in row_checks),
            release_sign=measure.release_sign,
            release_sign_holds=violations == 0,
            release_sign_violations=violations,
        )
