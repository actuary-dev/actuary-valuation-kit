"""Directional sensitivities, asymmetry, convexity, duration and kink location (section 9.3).

V(-h), V0 and V(+h) are a measure on the down-shocked, base and up-shocked runs; h is the
shock size in the curve's units (0.01 for 100 bp).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Final

from avk_agents.analytics.registry import analytic
from avk_agents.schemas.provenance import Frozen

EFFECTIVE_DURATION_UNIT: Final = "duration"


class Directional(Frozen):
    down: float  # dV- = V(-h) - V0
    up: float  # dV+ = V(+h) - V0


@analytic("value")
def directional(v_minus: float, v0: float, v_plus: float) -> Directional:
    return Directional(down=v_minus - v0, up=v_plus - v0)


@analytic("rate")
def asymmetry_ratio(v_minus: float, v0: float, v_plus: float) -> float | None:
    """|dV-| / |dV+|: above 1 the down shock moves the measure more. None when dV+ is zero."""
    up = v_plus - v0
    if up == 0:
        return None
    return abs(v_minus - v0) / abs(up)


@analytic("rate")
def convexity(v_minus: float, v0: float, v_plus: float, h: float) -> float | None:
    """(V(+h) + V(-h) - 2 V0) / (V0 h^2); None when V0 or h is zero."""
    if v0 == 0 or h == 0:
        return None
    return math.fsum([v_plus, v_minus, -2 * v0]) / (v0 * h * h)


@analytic("rate")
def effective_duration(v_minus: float, v0: float, v_plus: float, h: float) -> float | None:
    """Signed duration (V(-h) - V(+h)) / (2 h V0), or None for zero V0 or h (plan §9.3)."""
    if v0 == 0 or h == 0:
        return None
    return (v_minus - v_plus) / (2 * h * v0)


class Kink(Frozen):
    shock: float  # interior ladder point where the slope changes most
    slope_change: float  # slope to the right minus slope to the left at that point
    shocks: tuple[float, ...]  # the ladder, sorted
    slopes: tuple[float, ...]  # slope of each segment between consecutive points
    slope_changes: tuple[float, ...]  # at each interior point (second differences)


@analytic("rate")
def kink_locator(ladder: Sequence[tuple[float, float]]) -> Kink:
    """The shock at which the piecewise-linear slope changes most: a guarantee or floor
    starting to bite. Ties go to the lowest shock. Needs three or more distinct shocks."""
    points = sorted(ladder)
    shocks = tuple(x for x, _ in points)
    if len(points) < 3 or len(set(shocks)) != len(shocks):
        raise ValueError("a kink needs at least three distinct shocks")
    slopes = tuple(
        (points[i + 1][1] - points[i][1]) / (points[i + 1][0] - points[i][0])
        for i in range(len(points) - 1)
    )
    changes = tuple(slopes[i] - slopes[i - 1] for i in range(1, len(slopes)))
    best = max(range(len(changes)), key=lambda i: (abs(changes[i]), -i))
    return Kink(
        shock=shocks[best + 1],
        slope_change=changes[best],
        shocks=shocks,
        slopes=slopes,
        slope_changes=changes,
    )
