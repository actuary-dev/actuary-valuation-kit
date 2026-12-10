"""Bind registered analytics to cached evidence (plan sections 5, 6.2, 7 and 9)."""

from __future__ import annotations

import inspect
from collections.abc import Sequence
from typing import Any

import polars as pl
from pydantic import BaseModel

from avk_agents.analytics import crossbasis as crossbasis
from avk_agents.analytics.attribution import DriverRanking
from avk_agents.analytics.parity_bridge import Reproduction
from avk_agents.analytics.registry import ANALYTICS
from avk_agents.catalog.evidence_cache import EvidenceCache
from avk_agents.schemas.provenance import EvidenceItem, Unit
from avk_agents.semantic.classes import classes_for, column_class
from avk_agents.semantic.registry import load

from .evidence import make_evidence

_OPTIONS = {
    "attribution.rank_drivers": {"materiality", "labels"},
    "attribution.sequential": {"labels"},
    "floors.monthly_discount_factors": {"timing"},
    "sensitivity.convexity": {"h"},
    "sensitivity.effective_duration": {"h"},
    "sensitivity.kink_locator": {"shocks"},
    "crossbasis.bridge": {"mapping", "split_at", "labels"},
    "identities.check_sum": {"tolerance_class", "monetary"},
}


def values(item: EvidenceItem) -> tuple[float | None, ...]:
    if item.shape == "scalar":
        return (item.value,)
    if item.vector is not None:
        return item.vector
    raise ValueError("Expected scalar or vector evidence")


def _scalar(item: EvidenceItem) -> float:
    if item.shape != "scalar" or item.value is None:
        raise ValueError("This analytic needs a defined scalar per evidence input")
    return item.value


def _series(items: Sequence[EvidenceItem], cache: EvidenceCache) -> tuple[float, ...]:
    result: list[float] = []
    for item in items:
        if item.shape == "table":
            frame = cache.read_table(item)
            if frame.width != 1 or not frame.dtypes[0].is_numeric():
                raise ValueError("A numeric analytic needs a one-column numeric evidence table")
            elements = tuple(frame.to_series().to_list())
        else:
            elements = values(item)
        if any(value is None for value in elements):
            raise ValueError("This analytic requires defined values")
        result.extend(float(value) for value in elements if value is not None)
    return tuple(result)


def _name(item: EvidenceItem) -> str:
    return item.measure or item.label


def _bound(
    name: str,
    items: Sequence[EvidenceItem],
    params: dict[str, Any],
    cache: EvidenceCache,
) -> tuple[list[Any], dict[str, Any]]:
    options = dict(params)
    if name == "parity_bridge.reproduces":
        candidate, golden = (cache.table_path(item) for item in items)
        columns = list(pl.read_parquet_schema(golden))
        return [candidate, golden], {"classes": classes_for(columns)}
    labels = options.pop("labels", [_name(item) for item in items])
    if (
        not isinstance(labels, list)
        or len(labels) != len(items)
        or any(type(label) is not str for label in labels)
    ):
        raise ValueError("Supply one text label per evidence item")
    if name == "crossbasis.bridge":
        split_at = options.pop("split_at", None)
        if split_at is None:
            split_at = next(
                (i for i, item in enumerate(items) if not _name(item).startswith("ifrs.")), 0
            )
        if type(split_at) is not int or not 0 < split_at < len(items):
            raise ValueError("Provide IFRS and Solvency II evidence or specify split_at")
        products = {item.filters["product"] for item in items if "product" in item.filters}
        if len(products) > 1:
            raise ValueError("A bridge must refer to one product")
        if products and "labels" not in params:
            product = next(iter(products))
            scr = crossbasis.mapping_registry().products.get(product, {}).get("sii_scr")
            endpoints = [
                i
                for i in range(split_at, len(items))
                if labels[i] == scr
                and len(items[i].provenance.run_ids) == 1
                and not items[i].provenance.parents
            ]
            if len(endpoints) == 2:
                labels[endpoints[0]], labels[endpoints[1]] = "opening", "closing"
        aliases = {
            "capital.equity": "market_equity",
            "capital.interest": "market_interest",
        }
        entries = [
            (aliases.get(label, label.removeprefix("ifrs.csm_bridge.")), _scalar(item))
            for label, item in zip(labels, items, strict=True)
        ]
        sides = [dict(entries[:split_at]), dict(entries[split_at:])]
        if sum(map(len, sides)) != len(entries):
            raise ValueError("Name each bridge line uniquely within its basis")
        return sides, options
    if name in {"attribution.rank_drivers", "attribution.sequential"}:
        if len(set(labels)) != len(labels):
            raise ValueError("Movement labels must be unique")
        return [
            [(label, _scalar(item)) for label, item in zip(labels, items, strict=True)]
        ], options
    if name in {"identities.check_sum", "waterfall.check_rollforward"}:
        if name == "identities.check_sum":
            return [_scalar(items[0]), _series(items[1:], cache)], options
        return [
            _scalar(items[0]),
            [(label, _scalar(item)) for label, item in zip(labels[1:-1], items[1:-1], strict=True)],
            _scalar(items[-1]),
        ], options
    if name == "sensitivity.kink_locator":
        shocks = options.pop("shocks", None)
        if shocks is None:
            series = _series(items, cache)
            points = list(zip(series[::2], series[1::2], strict=True))
        else:
            points = list(zip(shocks, (_scalar(item) for item in items), strict=True))
        return [points], options
    if name == "floors.guarantee_cost":
        return [
            [_series([item], cache) for item in items[:-1]],
            _series(items[-1:], cache),
        ], options
    if name == "floors.monthly_discount_factors":
        return [_series(items, cache)], options
    if name in {"floors.bite", "ratios.book_ratio", "identities.seriatim_matches_aggregate"}:
        arguments: list[Any] = [_series([item], cache) for item in items]
        if name == "identities.seriatim_matches_aggregate" and len(items) == 2:
            arguments[1] = _scalar(items[1])
        return arguments, options
    return [_scalar(item) for item in items], options


def dispatch(
    name: str,
    items: Sequence[EvidenceItem],
    params: dict[str, Any],
    cache: EvidenceCache,
    *,
    tool: str = "run_analytic",
    details: dict[str, Any] | None = None,
) -> tuple[EvidenceItem, ...]:
    """Dispatch by registry name with an evidence-only numeric input boundary."""
    spec = ANALYTICS.get(name)
    if spec is None:
        raise ValueError("The analytic is not available for evidence inputs")
    if not items or set(params) - _OPTIONS.get(name, set()):
        raise ValueError("The analytic requires evidence inputs and supported parameters")
    options = params
    if name == "identities.check_sum":
        if params.get("tolerance_class", "value") not in {"value", "decrement", "rate"}:
            raise ValueError("Select a numeric tolerance class")
        layer = load()
        columns = [layer.measures.get(item.measure or "") for item in items]
        if any(
            column_class(column.column or item.measure or "") == "decrement"
            if column
            else column_class(item.measure or "") == "decrement"
            for item, column in zip(items, columns, strict=True)
        ):
            options = {**params, "tolerance_class": "decrement"}
    source = items[0]
    outputs: dict[str, Any]
    if name == "attribution.delta" and len(items) == 2 and source.shape == "vector":
        if items[1].shape != "vector":
            raise ValueError("Both delta inputs must have the same shape")
        outputs = {
            "": tuple(
                None if a is None or b is None else spec.function(a, b)
                for a, b in zip(values(source), values(items[1]), strict=True)
            )
        }
    elif (
        name == "attribution.delta"
        and len(items) == 2
        and all(item.shape == "scalar" for item in items)
        and any(item.value is None for item in items)
    ):
        outputs = {"": None}
    else:
        args, keywords = _bound(name, items, options, cache)
        inspect.signature(spec.function).bind(*args, **keywords)
        raw = spec.function(*args, **keywords)
        if details is not None and isinstance(raw, DriverRanking):
            details.update(primary=raw.primary, tied=raw.tied)
        if details is not None and isinstance(raw, Reproduction):
            details.update(parity=raw.verdict)
        if isinstance(raw, BaseModel):
            outputs = {
                key: value
                for key, value in raw
                if (
                    value is None
                    or type(value) in (float, int)
                    or (isinstance(value, tuple) and all(type(v) in (float, int) for v in value))
                    or (isinstance(value, tuple) and value and isinstance(value[0], BaseModel))
                )
            }
        else:
            outputs = {"": raw}
        if isinstance(raw, DriverRanking):
            for driver in raw.drivers:
                outputs[f"{driver.name}.value"] = driver.value
                outputs[f"{driver.name}.share"] = driver.share
        if name == "crossbasis.bridge":
            for line in raw:
                for basis in ("ifrs", "sii"):
                    amount = getattr(line, basis)
                    if amount is not None:
                        outputs[f"{line.line}.{basis}"] = amount
    evidence = []
    for field, value in outputs.items():
        unit: Unit = source.unit
        if name == "attribution.pct_change":
            unit = "percent_points"
        elif field == "binding_share" or field.endswith(".share"):
            unit = "fraction"
        elif field in {"items", "binding"}:
            unit = "count"
        elif name in {
            "sensitivity.asymmetry_ratio",
            "sensitivity.effective_duration",
            "sensitivity.convexity",
            "floors.monthly_discount_factors",
        }:
            unit = "ratio"
        kwargs: dict[str, Any]
        if isinstance(value, tuple) and value and isinstance(value[0], BaseModel):
            frame = pl.DataFrame([row.model_dump() for row in value])
            kwargs = {"table_ref": cache.write_table(frame)}
        elif isinstance(value, tuple):
            kwargs = {"vector": tuple(float(v) if v is not None else None for v in value)}
        else:
            kwargs = {"value": float(value) if value is not None else None}
        measure = source.measure if name == "attribution.delta" else name
        label = f"{name}.{field}" if field else f"{name} ({source.label})"
        if name == "attribution.delta" and tool == "compare_runs":
            label = f"Change in {source.label}"
        item = make_evidence(
            tool,
            label,
            parents=items,
            source=source,
            function=spec.qualified_name,
            arguments={
                "evidence_ids": [item.evidence_id for item in items],
                "params": options,
                "output": field,
            },
            measure=measure,
            unit=unit,
            **kwargs,
        )
        evidence.append(cache.put(item))
    return tuple(evidence)
