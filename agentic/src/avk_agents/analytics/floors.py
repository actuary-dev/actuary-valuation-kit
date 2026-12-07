"""Reserve floors and guarantees (section 9.1 row 4, section 9.3 mechanisms N1 and N3)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Literal

from avk_agents.analytics.registry import analytic
from avk_agents.schemas.provenance import Frozen


class FloorBite(Frozen):
    held: float  # sum of held reserves
    unfloored: float  # sum of reserves before floors
    bite: float  # held - unfloored, exactly rounded
    items: int  # values compared (policies when seriatim values are passed)
    binding: int  # items whose held value exceeds the unfloored value
    binding_share: float | None


@analytic("value")
def bite(held: Sequence[float], unfloored: Sequence[float]) -> FloorBite:
    """How much the floors add: held - unfloored, summed, and how many items they bind.

    For the UNIT_LINKED general fund, held is `gf_reserve_held` and unfloored is
    `gf_reserve_dcf`. Pass seriatim values for policy counts; with aggregate totals the counts
    describe the totals, not policies.
    """
    if len(held) != len(unfloored) or not held:
        raise ValueError("held and unfloored values must pair up")
    binding = sum(h > u for h, u in zip(held, unfloored, strict=True))
    return FloorBite(
        held=math.fsum(held),
        unfloored=math.fsum(unfloored),
        bite=math.fsum([*held, *(-u for u in unfloored)]),
        items=len(held),
        binding=binding,
        binding_share=binding / len(held),
    )


@analytic("value")
def monthly_discount_factors(
    annual_rates: Sequence[float], timing: Literal["end", "start"] = "end"
) -> tuple[float, ...]:
    """Discount factor for each projection month from annual effective rates, month by month:
    v_t = prod over s of (1 + r_s)^(-1/12), for s <= t ("end" of month t) or s < t ("start").

    The timing convention is the caller's to match with the engine column being discounted.
    """
    factors = []
    running = 1.0
    for rate in annual_rates:
        if rate <= -1:
            raise ValueError("annual rates must exceed -100%")
        step = (1.0 + rate) ** (-1.0 / 12.0)
        if timing == "start":
            factors.append(running)
            running *= step
        else:
            running *= step
            factors.append(running)
    return tuple(factors)


@analytic("value")
def guarantee_cost(outgo: Sequence[Sequence[float]], discount_factors: Sequence[float]) -> float:
    """Present value of guarantee outgo columns (maturity top-ups, DPF guarantee, highest
    NAV): the sum over columns and months of outgo x discount factor, exactly rounded."""
    terms: list[float] = []
    for column in outgo:
        if len(column) != len(discount_factors):
            raise ValueError("each outgo column needs one discount factor per month")
        terms.extend(value * factor for value, factor in zip(column, discount_factors, strict=True))
    return math.fsum(terms)
