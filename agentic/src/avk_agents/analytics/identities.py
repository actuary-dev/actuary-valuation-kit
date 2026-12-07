"""Additive identities between measures, e.g. UL total reserve = unit + non-unit reserve."""

from __future__ import annotations

import math
from collections.abc import Sequence

from avk.testing.parity import ToleranceClass

from avk_agents.analytics.registry import analytic
from avk_agents.analytics.tolerance import allowed, scale_of
from avk_agents.schemas.provenance import Frozen


class IdentityCheck(Frozen):
    total: float
    components: tuple[float, ...]
    component_sum: float  # exactly rounded
    residual: float  # total - sum of components, exactly rounded
    allowed: float
    holds: bool


@analytic("value")
def check_sum(
    total: float,
    components: Sequence[float],
    *,
    tolerance_class: ToleranceClass = "value",
    monetary: bool = True,
) -> IdentityCheck:
    """Whether total = sum of components under the tolerance class.

    The residual is the exactly rounded value of total - sum(components), so it reports the
    stored numbers' own discrepancy, free of summation-order error.
    """
    if not components:
        raise ValueError("an identity needs at least one component")
    residual = math.fsum([total, *(-c for c in components)])
    scale = scale_of([total, *components])
    limit = allowed(tolerance_class, total, scale, monetary=monetary)
    return IdentityCheck(
        total=total,
        components=tuple(components),
        component_sum=math.fsum(components),
        residual=residual,
        allowed=limit,
        holds=abs(residual) <= limit,
    )


@analytic("value")
def seriatim_matches_aggregate(seriatim: Sequence[float], aggregate: float) -> IdentityCheck:
    """Sum of per-policy values equals the aggregate at the same step (gap G8)."""
    return check_sum(aggregate, seriatim)
