"""Deterministic analytics library (plan section 7).

Every derived number comes from a registered function here; importing this package registers
them all in `registry.ANALYTICS` with the tolerance class of their result.
"""

from avk_agents.analytics import (
    attribution,
    crossbasis,
    floors,
    identities,
    parity_bridge,
    ratios,
    sensitivity,
    waterfall,
)
from avk_agents.analytics.registry import ANALYTICS, AnalyticSpec, analytic

__all__ = [
    "ANALYTICS",
    "AnalyticSpec",
    "analytic",
    "attribution",
    "crossbasis",
    "floors",
    "identities",
    "parity_bridge",
    "ratios",
    "sensitivity",
    "waterfall",
]
