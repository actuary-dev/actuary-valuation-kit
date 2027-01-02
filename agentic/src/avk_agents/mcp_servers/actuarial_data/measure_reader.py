"""Extend the catalogue resolver with case, step and grouping controls (plan section 6.2)."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from avk_agents.analytics.ratios import book_ratio
from avk_agents.catalog.measures import STEP, MeasureError, Resolver, _identifier, _literal
from avk_agents.catalog.run_store import RunStoreError
from avk_agents.governance.redaction import denied_field
from avk_agents.schemas.provenance import EvidenceItem
from avk_agents.semantic.registry import Measure

SCENARIO = "Scenario"


class MeasureReader(Resolver):
    def read(
        self,
        run_id: str,
        measure: Measure,
        product: str,
        *,
        group_by: Sequence[str],
        filters: Mapping[str, str],
        case: str,
        scenario: str | None,
        step: int | None,
        row_product: str | None = None,
    ) -> list[EvidenceItem]:
        """Resolve a registered measure without exposing policy-level rows."""
        self._check(run_id, measure, product)
        if case not in ("Base", *self.store.ref(run_id).cases):
            raise MeasureError("The case is not in this run")
        if measure.kind == "bridge":
            raise MeasureError("Use get_rollforward for roll-forward balances")
        default = not (group_by or filters or scenario is not None or step is not None)
        if measure.kind == "derived":
            if default:
                return [self.get_measure(run_id, measure.key, product=product, case=case)]
            raise MeasureError("Resolve grouped component measures and apply run_analytic")
        fallback = False
        if measure.key in {"ifrs.bel_current", "ifrs.ra_current"} and case == "Base":
            try:
                self._table(run_id, measure, product, case, None)
            except RunStoreError:
                measure = measure.model_copy(update={"table": "{product}_IFRS17_group_output"})
                fallback = True
        table = self._table(run_id, measure, product, case, None)
        optional = table.name == "us_reserves" and "USAnnuityReserves" in measure.run_types
        if (
            default
            and not fallback
            and not optional
            and SCENARIO not in table.columns
            and not (measure.kind == "ratio" and measure.denominator is not None)
        ):
            return [self.get_measure(run_id, measure.key, product=product, case=case)]
        assert measure.column is not None
        if len(set(group_by)) != len(group_by) or any(
            name not in table.columns or denied_field(name)
            for name in (*group_by, *filters, *measure.selectors)
        ):
            raise MeasureError("Grouping and filter fields must be public columns in the table")
        if any(table.classes[name] not in {"identifier", "text"} for name in group_by):
            raise MeasureError("Group by named dimensions, not output amounts")
        if scenario is not None and SCENARIO not in table.columns:
            raise MeasureError("The table has no scenario dimension")
        if any(
            name in filters and filters[name] != value for name, value in measure.selectors.items()
        ):
            raise MeasureError("The filter conflicts with the measure's fixed selection")
        where = {**filters, **measure.selectors}
        if "Product" in table.columns:
            selected_product = row_product or product
            if "Product" in where and where["Product"] != selected_product:
                raise MeasureError("The product filter conflicts with the measure product")
            where["Product"] = selected_product
        if scenario is not None:
            if SCENARIO in where and where[SCENARIO] != scenario:
                raise MeasureError("Conflicting scenario selection")
            where[SCENARIO] = scenario
        if SCENARIO in table.columns and SCENARIO not in where and SCENARIO not in group_by:
            raise MeasureError("Select a scenario or group by Scenario")
        if step is not None and (step < 0 or STEP not in table.columns):
            raise MeasureError("The selected projection step is unavailable")
        selected_step = step if step is not None else self._step(measure, product)
        if STEP in table.columns and selected_step is not None:
            if STEP in where and where[STEP] != str(selected_step):
                raise MeasureError("Conflicting step selection")
            where[STEP] = str(selected_step)
        recompute = measure.kind == "ratio" and measure.denominator is not None
        values: tuple[str, ...]
        if recompute:
            assert measure.numerator is not None and measure.denominator is not None
            values = (measure.numerator, measure.denominator)
        else:
            values = (measure.column,)
        if any(col not in table.columns for col in values):
            raise MeasureError("The required measure column is absent")
        time_series = STEP in table.columns and selected_step is None and STEP not in group_by
        keys = tuple(group_by) + ((STEP,) if time_series else ())
        columns = ", ".join(_identifier(c) for c in (*keys, *values))
        sql = f"SELECT {columns} FROM {_identifier(table.view)}"
        if where:
            sql += " WHERE " + " AND ".join(
                f"{_identifier(c)} = {_literal(v)}" for c, v in sorted(where.items())
            )
        order_by = ", ".join(
            f"CAST({_identifier(c)} AS BIGINT)" if c == STEP else _identifier(c) for c in keys
        )
        sql += f" ORDER BY {order_by or 'ALL'}"
        groups: dict[tuple[Any, ...], list[tuple[Any, ...]]] = defaultdict(list)
        for row in self._select(sql):
            amounts = row[len(keys) :]
            if optional and amounts == (None,):
                continue
            groups[row[: len(keys)]].append(amounts)
        if not groups and not optional:
            raise MeasureError("No rows match the selected measure")

        def reduce(rows: list[tuple[Any, ...]]) -> float | None:
            if recompute:
                return book_ratio([r[0] for r in rows], [r[1] for r in rows])
            if len(rows) == 1:
                result = rows[0][0]
                return float(result) if result is not None and math.isfinite(result) else None
            if measure.aggregation != "sum":
                raise MeasureError("This measure cannot be summed across the selected rows")
            return math.fsum(r[0] for r in rows)

        product_label = row_product or product
        filters_out = {"product": product_label, "case": case, **where}
        vectors: dict[tuple[Any, ...], list[float | None]] = defaultdict(list)
        result = []

        def evidence(
            group: tuple[Any, ...],
            value: float | None = None,
            vector: tuple[float | None, ...] | None = None,
        ) -> EvidenceItem:
            fields = dict(zip(group_by, map(str, group), strict=True))
            label = ", ".join(f"{k}={v}" for k, v in fields.items())
            return self._item(
                run_id=run_id,
                measure=measure,
                label=f"{measure.label} ({product_label}, {case})"
                + (f", step {selected_step}" if selected_step is not None else "")
                + (f", {label}" if label else ""),
                key=measure.key,
                sign=measure.sign,
                step=selected_step,
                filters={**filters_out, **fields},
                table=table,
                sql=sql,
                value=value,
                vector=vector,
            )

        for group, rows in groups.items():
            value = reduce(rows)
            if time_series:
                vectors[group[:-1]].append(value)
            else:
                result.append(evidence(group, value))
        return (
            result
            if not time_series
            else [evidence(group, vector=tuple(vector)) for group, vector in vectors.items()]
        )
