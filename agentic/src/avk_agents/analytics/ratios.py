"""Book ratios (`*_pp` columns) recomputed from amounts (gap G7, PR #5 fix 8).

A book ratio is the sum of a held amount divided by the sum of its eligible lives: amounts
200 and 600 with eligible lives 1 and 3 give 800 / 4 = 200, not 200 + 200 = 400
(docs/output-conventions.md). Ratios are never summed or averaged.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from avk_agents.analytics.registry import analytic


@analytic("value")
def book_ratio(numerators: Sequence[float], denominators: Sequence[float]) -> float | None:
    """sum(numerators) / sum(denominators); None (undefined, never zero) for a zero
    denominator, as the engine exports a blank."""
    if not numerators or not denominators:
        raise ValueError("a book ratio needs amounts and eligible lives")
    denominator = math.fsum(denominators)
    if denominator == 0:
        return None
    return math.fsum(numerators) / denominator


@analytic("value")
def implied_denominator(amount: float, ratio: float) -> float | None:
    """Eligible lives implied by an amount and its book ratio (amount / ratio); None when the
    ratio is zero or undefined. For products that do not export the denominator."""
    if ratio == 0 or math.isnan(ratio):
        return None
    return amount / ratio
