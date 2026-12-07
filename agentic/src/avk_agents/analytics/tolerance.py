"""Scalar comparisons under the engine's single tolerance policy.

The numbers come from `avk.testing.parity` (CLASS_RULES and its floors); the rule is the one
`parity.compare` applies to each value: |candidate - golden| <= max(floor, relative x |golden|
+ absolute x scale), where scale is the largest magnitude in the compared set. A test checks
that this agrees with `parity.compare` at the boundary.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

from avk.testing.parity import (
    CHANGE_PCT_ABSOLUTE_FLOOR,
    CLASS_RULES,
    VALUE_ABSOLUTE_FLOOR,
    ToleranceClass,
)


def floor_for(
    tolerance_class: ToleranceClass, *, monetary: bool, change_pct: bool = False
) -> float:
    if tolerance_class == "value" and monetary:
        return VALUE_ABSOLUTE_FLOOR
    if tolerance_class == "rate" and change_pct:
        return CHANGE_PCT_ABSOLUTE_FLOOR
    return 0.0


def scale_of(values: Iterable[float]) -> float:
    """The largest finite magnitude, as parity scales an aggregate column."""
    return max((abs(v) for v in values if math.isfinite(v)), default=0.0)


def allowed(
    tolerance_class: ToleranceClass,
    golden: float,
    scale: float,
    *,
    monetary: bool = True,
    change_pct: bool = False,
) -> float:
    relative, absolute = CLASS_RULES[tolerance_class]
    floor = floor_for(tolerance_class, monetary=monetary, change_pct=change_pct)
    return max(floor, relative * abs(golden) + absolute * scale)


def within(
    tolerance_class: ToleranceClass,
    candidate: float,
    golden: float,
    scale: float,
    *,
    monetary: bool = True,
    change_pct: bool = False,
) -> bool:
    """Whether `candidate` matches `golden` under the class rule (NaN only matches NaN)."""
    if math.isnan(candidate) or math.isnan(golden):
        return math.isnan(candidate) and math.isnan(golden)
    if math.isinf(golden) or math.isinf(candidate):
        return candidate == golden
    limit = allowed(tolerance_class, golden, scale, monetary=monetary, change_pct=change_pct)
    return abs(candidate - golden) <= limit
