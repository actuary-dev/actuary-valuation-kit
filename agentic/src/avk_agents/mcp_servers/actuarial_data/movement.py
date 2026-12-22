"""Step-matched, privacy-preserving movement attribution (plan sections 6.2, 9.1 and 15)."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import polars as pl

from avk_agents.analytics.attribution import delta, rank_drivers
from avk_agents.analytics.identities import check_sum

POLICY = "Policy_Number"
DIMENSION = "dimension"
AMOUNT = "amount"
Status = Literal["stayer", "new", "exit", "all"]


@dataclass(frozen=True)
class Cell:
    key: str
    status: Status
    policies: int
    movement: float
    rank: int


@dataclass(frozen=True)
class Movement:
    reconciles: bool
    cells: tuple[Cell, ...]
    unexplained: float
    closes: bool | None = None
    other_attributable: float | None = None
    other_groups: int = 0
    other_policies: int = 0
    suppressed: float | None = None
    suppressed_policies: int | None = None


def attribute(
    before: pl.DataFrame,
    after: pl.DataFrame,
    aggregate_a: float,
    aggregate_b: float,
    *,
    top_n: int,
    min_cell: int,
) -> Movement:
    """Reconcile both books before performing an outer join on unique policy numbers."""
    total = delta(aggregate_a, aggregate_b)
    for frame, aggregate in ((before, aggregate_a), (after, aggregate_b)):
        if frame[POLICY].null_count() or frame[POLICY].n_unique() != frame.height:
            raise ValueError("Seriatim policy identifiers must be unique and complete")
        amounts = frame[AMOUNT].to_list()
        if any(value is None or not math.isfinite(value) for value in amounts):
            raise ValueError("Seriatim amounts must be finite and complete")
        if not check_sum(aggregate, amounts or [0.0]).holds:
            return Movement(False, (), total, check_sum(total, [0.0]).holds)
    counts: dict[tuple[str, Status], list[float]] = defaultdict(list)
    joined = before.join(after, on=POLICY, how="full", suffix="_b", coalesce=True)
    for row in joined.iter_rows(named=True):
        a, b = row[AMOUNT], row[AMOUNT + "_b"]
        status: Status = "new" if a is None else ("exit" if b is None else "stayer")
        dimension = row[DIMENSION] if b is None else row[DIMENSION + "_b"]
        key = str(dimension) if dimension is not None else "(missing)"
        counts[(key, status)].append(delta(a or 0.0, b or 0.0))
    closure = check_sum(total, [value for group in counts.values() for value in group] or [0.0])
    public: dict[tuple[str, Status], list[float]] = {}
    other: list[float] = []
    for cell_key, values in sorted(counts.items()):
        if len(values) < min_cell or cell_key[0] == "other":
            other.extend(values)
        else:
            public[cell_key] = values
    # Keep a small residual cell from being disclosed by subtraction from the headline.
    if other and len(other) < min_cell and public:
        merge = min(public, key=lambda key: (len(public[key]), key))
        other.extend(public.pop(merge))
    merged: tuple[str, Status] = ("other", "all")
    if len(other) >= min_cell:
        public[merged] = other
    keys = sorted(public)
    ranked = (
        rank_drivers([(str(i), math.fsum(public[k])) for i, k in enumerate(keys)]) if keys else None
    )
    cells = []
    omitted = []
    other_policies = 0
    # A book below the threshold has only its whole-book subtotal.
    suppressed = math.fsum(other) if other and len(other) < min_cell else None
    for index, driver in enumerate(ranked.drivers if ranked else ()):
        key, status = keys[int(driver.name)]
        policies = len(public[(key, status)])
        if index < top_n:
            cells.append(Cell(key, status, policies, driver.value, driver.rank))
        elif (key, status) == merged:
            # Keep the pool whole at every display limit and count it only once.
            suppressed = driver.value
        else:
            omitted.append(driver.value)
            other_policies += policies
    return Movement(
        reconciles=True,
        cells=tuple(cells),
        unexplained=closure.residual,
        closes=closure.holds,
        other_attributable=math.fsum(omitted) if omitted else None,
        other_groups=len(omitted),
        other_policies=other_policies,
        suppressed=suppressed,
        suppressed_policies=len(other)
        if suppressed is not None and len(other) >= min_cell
        else None,
    )


def residual(total: float, cells: Sequence[float]) -> float:
    """Subtract the given movements from the aggregate movement."""
    return math.fsum([total, *(-value for value in cells)])
