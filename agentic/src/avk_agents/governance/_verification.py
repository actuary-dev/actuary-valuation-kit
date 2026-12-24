"""Parity and immutable provenance comparisons for audit A3 and A4 (plan §8.6)."""

from __future__ import annotations

from collections.abc import Mapping
from math import isfinite

from avk_agents.analytics import ANALYTICS
from avk_agents.analytics.tolerance import scale_of, within
from avk_agents.schemas.provenance import (
    EvidenceItem,
    canonical_json,
    result_sha256,
    seal,
    sha256_hex,
)
from avk_agents.semantic.classes import column_class
from avk_agents.semantic.registry import load


def analytic_name(item: EvidenceItem) -> str:
    return (item.provenance.function or "").removeprefix("avk_agents.analytics.")


def is_derived(item: EvidenceItem) -> bool:
    provenance = item.provenance
    return (
        bool(provenance.parents)
        or analytic_name(item) in ANALYTICS
        or "run_analytic" in provenance.tool.split("@", 1)[0]
    )


def measure_column(item: EvidenceItem) -> str:
    measure = load().measures.get(item.measure or "")
    return measure.column if measure and measure.column else item.measure or ""


def _values(item: EvidenceItem) -> tuple[float | None, ...]:
    if item.shape == "scalar" and item.vector is None and item.table_ref is None:
        return (item.value,)
    if (
        item.shape == "vector"
        and item.vector is not None
        and item.value is None
        and item.table_ref is None
    ):
        return item.vector
    if item.shape == "table" and item.table_ref and item.value is None and item.vector is None:
        return ()
    raise ValueError("Evidence payload does not match its shape")


def valid_result(item: EvidenceItem) -> bool:
    provenance = item.provenance
    try:
        return (
            all(value is None or isfinite(value) for value in _values(item))
            and (
                provenance.query_sql is None
                or (provenance.query_sha256 == sha256_hex(provenance.query_sql.encode("utf-8")))
            )
            and (
                provenance.arguments is None
                or provenance.arguments_sha256 == sha256_hex(canonical_json(provenance.arguments))
            )
            and all(source.sha256 is not None for source in provenance.source_files)
            and bool(provenance.run_ids)
            and bool(provenance.source_files)
            and provenance.result_sha256
            == result_sha256(value=item.value, vector=item.vector, table_ref=item.table_ref)
            and item.evidence_id == seal(item).evidence_id
        )
    except (ValueError, TypeError, KeyError):
        return False


def source_match(original: EvidenceItem, fresh: EvidenceItem) -> bool:
    a, b = original.provenance, fresh.provenance
    # Output files are compared against a fresh read behind Verifier.refetch.
    return (
        set(a.run_ids) == set(b.run_ids)
        and {(p.path, p.sha256, p.logical_name) for p in a.source_files}
        == {(p.path, p.sha256, p.logical_name) for p in b.source_files}
        and a.query_sql == b.query_sql
        and a.query_sha256 == b.query_sha256
    )


def result_match(original: EvidenceItem, fresh: EvidenceItem, *, derived: bool = False) -> bool:
    if not valid_result(fresh):
        return False
    fields = ("shape", "measure", "basis", "step", "unit", "sign_convention", "filters")
    if any(getattr(original, key) != getattr(fresh, key) for key in fields):
        return False
    if original.shape == "table":
        return (
            original.table_ref == fresh.table_ref
            and original.provenance.result_sha256 == fresh.provenance.result_sha256
        )

    column = measure_column(original)
    tolerance = column_class(column)
    if tolerance not in {"decrement", "identifier", "text", "list"}:
        spec = ANALYTICS.get(analytic_name(original)) if derived else None
        if spec is not None:
            tolerance = spec.tolerance
        elif original.unit in {"fraction", "percent_points", "basis_points", "ratio"}:
            tolerance = "rate"
    before, after = _values(original), _values(fresh)
    scale = scale_of(value for value in (*before, *after) if value is not None)
    return len(before) == len(after) and all(
        a is b
        if a is None or b is None
        else within(
            tolerance,
            b,
            a,
            scale,
            monetary=original.unit == "currency",
            change_pct=column.lower().endswith("_change_pct"),
        )
        for a, b in zip(before, after, strict=True)
    )


def derived_sources(item: EvidenceItem, parents: Mapping[str, EvidenceItem]) -> bool:
    """Derived provenance should carry the run and file digests of its input evidence."""
    sources = {(p.path, p.sha256) for p in item.provenance.source_files}
    runs = set(item.provenance.run_ids)
    return all(
        set(parent.provenance.run_ids) <= runs
        and {(p.path, p.sha256) for p in parent.provenance.source_files} <= sources
        for parent in parents.values()
    )
