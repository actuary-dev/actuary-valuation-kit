"""Movements between runs: deltas, percentage changes, sequential attribution, driver ranking.

Totals use `math.fsum`, which is exactly rounded and independent of order (gap G12).
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from avk_agents.analytics.registry import analytic
from avk_agents.analytics.tolerance import allowed, scale_of, within
from avk_agents.schemas.provenance import Frozen


class Movement(Frozen):
    name: str
    value: float


@analytic("value")
def delta(a: float, b: float) -> float:
    """b - a."""
    return b - a


@analytic("rate")
def pct_change(a: float, b: float) -> float | None:
    """(b - a) / a x 100, as the engine writes `*_change_pct` in cases_impact.csv.

    A change from zero is undefined (None, never zero). Zero to zero is 0.0, as the engine
    writes it.
    """
    if a == 0:
        return 0.0 if b == 0 else None
    return (b - a) / a * 100


class SequentialAttribution(Frozen):
    opening: float  # V_0
    closing: float  # V_n
    movements: tuple[Movement, ...]  # V_k - V_(k-1), named after step k
    total: float  # V_n - V_0
    residual: float  # sum of movements - (V_n - V_0), exactly rounded
    allowed: float  # value-class tolerance on the total
    telescopes: bool


@analytic("value")
def sequential(values_by_step: Sequence[tuple[str, float]]) -> SequentialAttribution:
    """Step movements of a chain of runs S0..Sn, with a telescoping check against Sn - S0.

    `values_by_step` is ordered: the first entry is the opening run, each later entry the run
    after switching one more input group to its closing version.
    """
    if len(values_by_step) < 2:
        raise ValueError("a sequential attribution needs at least two runs")
    values = [value for _, value in values_by_step]
    movements = tuple(
        Movement(name=values_by_step[k][0], value=values[k] - values[k - 1])
        for k in range(1, len(values))
    )
    opening, closing = values[0], values[-1]
    residual = math.fsum([*(m.value for m in movements), -closing, opening])
    limit = allowed("value", closing - opening, scale_of(values))
    return SequentialAttribution(
        opening=opening,
        closing=closing,
        movements=movements,
        total=closing - opening,
        residual=residual,
        allowed=limit,
        telescopes=abs(residual) <= limit,
    )


class Driver(Frozen):
    rank: int  # 1 is the largest movement
    name: str
    value: float
    share: float | None  # |value| / gross movement; None when every movement is zero
    material: bool  # |value| >= materiality x gross movement


class DriverRanking(Frozen):
    drivers: tuple[Driver, ...]
    gross: float  # sum of |movements|
    net: float  # sum of movements
    materiality: float
    primary: str | None  # the unique top driver; None on a tie or when nothing moved
    tied: tuple[str, ...]  # drivers tied for first within value tolerance (two or more)


@analytic("value")
def rank_drivers(
    movements: Sequence[tuple[str, float]], materiality: float = 0.05
) -> DriverRanking:
    """Order movements by absolute size (then name), flag material ones and find the primary.

    Two movements whose sizes agree within the value tolerance tie; a tie for first is
    reported as a tie and has no primary driver.
    """
    if not movements:
        raise ValueError("no movements to rank")
    if not 0 <= materiality <= 1:
        raise ValueError("materiality is a fraction of the gross movement")
    ordered = sorted(movements, key=lambda item: (-abs(item[1]), item[0]))
    gross = math.fsum(abs(value) for _, value in ordered)
    drivers = tuple(
        Driver(
            rank=index + 1,
            name=name,
            value=value,
            share=abs(value) / gross if gross > 0 else None,
            material=gross > 0 and abs(value) >= materiality * gross,
        )
        for index, (name, value) in enumerate(ordered)
    )
    top = abs(ordered[0][1])
    tied = tuple(d.name for d in drivers if within("value", abs(d.value), top, top))
    nothing_moved = gross == 0
    return DriverRanking(
        drivers=drivers,
        gross=gross,
        net=math.fsum(value for _, value in ordered),
        materiality=materiality,
        primary=None if nothing_moved or len(tied) > 1 else ordered[0][0],
        tied=tied if len(tied) > 1 else (),
    )
