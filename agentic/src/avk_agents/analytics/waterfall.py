"""Roll-forward closure: opening + sum of movements = closing.

Labels are not trusted: a release stored as a negative movement (gap G7) is added as stored,
and the check verifies the arithmetic rather than the description.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from avk_agents.analytics.attribution import Movement
from avk_agents.analytics.registry import analytic
from avk_agents.analytics.tolerance import allowed, scale_of
from avk_agents.schemas.provenance import Frozen


class RollforwardCheck(Frozen):
    opening: float
    movements: tuple[Movement, ...]
    closing: float
    implied_closing: float  # opening + sum of movements, exactly rounded
    residual: float  # opening + sum of movements - closing, exactly rounded
    allowed: float  # value class (1e-6 relative + 1e-8 x scale, money floor 1e-5)
    closes: bool


@analytic("value")
def check_rollforward(
    opening: float,
    movements: Sequence[tuple[str, float]],
    closing: float,
    *,
    monetary: bool = True,
) -> RollforwardCheck:
    """Residual and closure under the value class; scale is the largest magnitude involved."""
    values = [value for _, value in movements]
    residual = math.fsum([opening, *values, -closing])
    limit = allowed("value", closing, scale_of([opening, closing, *values]), monetary=monetary)
    return RollforwardCheck(
        opening=opening,
        movements=tuple(Movement(name=name, value=value) for name, value in movements),
        closing=closing,
        implied_closing=math.fsum([opening, *values]),
        residual=residual,
        allowed=limit,
        closes=abs(residual) <= limit,
    )
