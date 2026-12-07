"""The analytics registry: every derived-number function, with its tolerance class.

`run_analytic` (actuarial-data-mcp, M1) dispatches through this registry, and audit check A4
recomputes a derived item under the tolerance class recorded here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from avk.testing.parity import ToleranceClass

F = TypeVar("F", bound=Callable[..., Any])


@dataclass(frozen=True)
class AnalyticSpec:
    name: str  # "<module>.<function>", e.g. "sensitivity.convexity"
    tolerance: ToleranceClass
    function: Callable[..., Any]

    @property
    def qualified_name(self) -> str:
        return f"avk_agents.analytics.{self.name}"


ANALYTICS: dict[str, AnalyticSpec] = {}


def analytic(tolerance: ToleranceClass) -> Callable[[F], F]:
    """Register a function under "<module>.<name>" with the tolerance class of its result."""

    def register(function: F) -> F:
        name = f"{function.__module__.rsplit('.', 1)[-1]}.{function.__name__}"
        if name in ANALYTICS:
            raise ValueError(f"analytic {name} registered twice")
        ANALYTICS[name] = AnalyticSpec(name, tolerance, function)
        return function

    return register
