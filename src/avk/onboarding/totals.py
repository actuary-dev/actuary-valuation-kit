"""Reconcile source units separately from the amounts written for valuation."""

import math
from collections.abc import Iterable
from dataclasses import dataclass

import polars as pl

from avk.onboarding.contracts import PolicyContract
from avk.onboarding.converting import Conversion
from avk.onboarding.mapping import Mapping
from avk.onboarding.source import SourceTable
from avk.runtime.errors import InputError


@dataclass(frozen=True)
class Control:
    """A source-system figure and the absolute difference its owner will allow."""

    name: str
    expected: float
    tolerance: float = 0


@dataclass(frozen=True)
class ControlResult:
    """Record a stated figure, the observed figure and their signed difference."""

    name: str
    expected: float
    tolerance: float
    found: float
    difference: float
    ties: bool


@dataclass(frozen=True)
class TotalGroup:
    """Prove a written subtotal from rows sharing one conversion factor."""

    rows: int
    source: float
    factor: float
    written: float
    filled: float
    frequency: int | None


@dataclass(frozen=True)
class Total:
    """Reconcile one field in its source unit and independently prove its written total."""

    field: str
    unit: str
    source: float
    excluded: float
    rejected: float
    accepted: float
    unreadable_rows: int
    written: float
    written_unit: str
    groups: tuple[TotalGroup, ...]
    ties: bool


def ties(left: float, right: float) -> bool:
    """Allow 1e-9 of the larger magnitude plus an absolute 1e-6."""
    return abs(left - right) <= 1e-9 * max(abs(left), abs(right)) + 1e-6


def sum_values(values: pl.Series) -> float:
    """Accumulate readable values with compensated summation."""
    return math.fsum(values.drop_nulls().to_list())


def reconcile(
    source: SourceTable,
    mapping: Mapping,
    contract: PolicyContract,
    conversion: Conversion,
    written: pl.DataFrame,
) -> tuple[Total, ...]:
    """Account for source data rows and prove each written amount in its output units."""
    accepted = conversion.accepted_mask
    excluded = conversion.excluded_mask
    rejected = ~(accepted | excluded)
    result = [
        Total(
            "rows",
            "data rows",
            source.frame.height,
            int(excluded.sum()),
            int(rejected.sum()),
            int(accepted.sum()),
            0,
            written.height,
            "data rows",
            (),
            int(accepted.sum()) == written.height,
        )
    ]
    for field in contract.fields:
        name = field.name
        amount = conversion.amounts.get(name)
        if amount is None:
            continue
        m = mapping.fields[name]
        actual = sum_values(written[name])
        original = amount.source
        source_total = sum_values(original)
        excluded_total = sum_values(original.filter(excluded))
        rejected_total = sum_values(original.filter(rejected))
        accepted_total = sum_values(original.filter(accepted))
        groups = []
        parts = pl.DataFrame(
            {
                "factor": amount.factor.filter(accepted),
                "source": original.filter(accepted),
                "fill": amount.effective.set(original.is_not_null(), None).filter(accepted),
                "frequency": conversion.frame["Premium Frequency"]
                if amount.modal is not None
                else pl.repeat(None, conversion.frame.height, dtype=pl.Int64, eager=True),
            }
        )
        for (frequency, factor), rows in parts.sort("frequency").group_by(
            "frequency", "factor", maintain_order=True
        ):
            subtotal, filled = sum_values(rows["source"]), sum_values(rows["fill"])
            groups.append(
                TotalGroup(
                    rows.height,
                    subtotal,
                    factor,
                    math.fsum((subtotal, filled)) * factor,
                    filled,
                    frequency,
                )
            )
        plain = "units" if field.kind == "quantity" else "currency units"
        result.append(
            Total(
                name,
                " ".join(filter(None, (None if m.scale == "1" else m.scale, m.unit))) or plain,
                source_total,
                excluded_total,
                rejected_total,
                accepted_total,
                original.null_count(),
                actual,
                "annual currency units" if m.unit in ("annual", "instalment") else plain,
                tuple(groups),
                ties(source_total, math.fsum((excluded_total, rejected_total, accepted_total)))
                and ties(actual, math.fsum(group.written for group in groups)),
            )
        )
    return tuple(result)


def control_results(
    totals: Iterable[Total], controls: Iterable[Control]
) -> tuple[ControlResult, ...]:
    """Compare supplied controls to the source or the written book as requested."""
    figures = {}
    for total in totals:
        figures[total.field] = total.source
        figures["written:" + total.field] = total.written
    results = []
    for control in controls:
        if control.name not in figures:
            raise InputError(f"Unknown control {control.name}. Use rows or an amount field.")
        if (
            not math.isfinite(control.expected)
            or not math.isfinite(control.tolerance)
            or control.tolerance < 0
        ):
            raise InputError("Use finite control figures and a nonnegative tolerance.")
        found = figures[control.name]
        difference = found - control.expected
        results.append(
            ControlResult(
                control.name,
                control.expected,
                control.tolerance,
                found,
                difference,
                abs(difference) <= control.tolerance,
            )
        )
    return tuple(results)
