"""The two conventions for a relative change, each with its own ID.

For a liability moving from -200 to -150 the value rises by 50 while the liability shrinks
by a quarter. Dividing by the size of the base gives +25% (the sign of the change); dividing
by the base itself gives -25% (how the amount moved relative to itself). Both are in use, so
every comparison names the one it shows.

An ID fixes the denominator and the treatment of a zero base. The column that shows the
figure decides its scale: `Relative_Change` is a ratio, `*_change_pct` is that ratio times 100.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

CHANGE_OVER_ABSOLUTE_BASE = "change_over_absolute_base"
CHANGE_OVER_SIGNED_BASE = "change_over_signed_base"


@dataclass(frozen=True)
class ChangeMetric:
    """What a relative change divides by and how to read its sign."""

    id: str
    label: str
    formula: str
    zero_base: str
    reading: str


CHANGE_METRICS: Mapping[str, ChangeMetric] = MappingProxyType(
    {
        metric.id: metric
        for metric in (
            ChangeMetric(
                CHANGE_OVER_ABSOLUTE_BASE,
                "Change over the size of the base",
                "(value - base) / |base|",
                "undefined for every zero base, also from zero to zero",
                "positive when the value rises, whatever the sign of the base",
            ),
            ChangeMetric(
                CHANGE_OVER_SIGNED_BASE,
                "Change over the base",
                "(value - base) / base",
                "0 from zero to zero, otherwise undefined",
                "positive when the amount moves away from zero on its own side, "
                "so a negative base reverses the sign of the change",
            ),
        )
    }
)


def require_metric(metric: str) -> ChangeMetric:
    """The metric's definition; an unknown ID is a `ValueError` naming the known ones."""
    if metric not in CHANGE_METRICS:
        raise ValueError(f"Unknown change metric {metric!r}: choose one of {list(CHANGE_METRICS)}")
    return CHANGE_METRICS[metric]


def relative_change(base: float | None, value: float | None, metric: str) -> float | None:
    """The change from `base` to `value` as a ratio under `metric`; None where it is
    undefined: a missing or NaN amount, or a zero base as the metric treats it."""
    require_metric(metric)
    if base is None or value is None or math.isnan(base) or math.isnan(value):
        return None
    if base == 0.0:
        return 0.0 if metric == CHANGE_OVER_SIGNED_BASE and value == 0.0 else None
    return (value - base) / (abs(base) if metric == CHANGE_OVER_ABSOLUTE_BASE else base)


def change_pct(base: float, value: float) -> float | None:
    """The `*_change_pct` figure of a case impact table: the signed-base ratio times 100.

    Published tables hold these bits, so the order of operations is fixed. A NaN amount
    gives NaN, as in those tables.
    """
    return (value - base) / base * 100 if base else (0.0 if value == 0 else None)
