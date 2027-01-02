"""The Solvency II standard formula beyond the life risks: market, default, operational risk, the
reliefs, the Solvency Capital Requirement and the Minimum Capital Requirement.

Section 4 of docs/solvency-ii.md. Every amount is an array over the year ends of the run-off, so
the risk margin uses the same formulas as today's requirement.
"""

from collections.abc import Sequence

import numpy as np

from avk.model.measures.stress import Array
from avk.runs.solvency_ii_settings import RuleVersion

EQUITY_TYPE_1, EQUITY_TYPE_2 = 0.39, 0.49  # DR 169(1)(c) and (2)(c), plus the adjustment
EQUITY_CORRELATION = 0.75  # DR 168(4)
SYMMETRIC_LIMIT = {"before_2027": 0.10, "from_2027": 0.13}  # Dir 106(3)
EQUITY_SPREAD = 0.75  # DR 164(3)
# Interest with equity, and interest with spread, when falling rates are the worse case.
FALLING = {"before_2027": (0.5, 0.5), "from_2027": (0.5, 0.25)}  # DR 164(3)
MODULES = 0.25  # Dir Annex IV(1): market, default, life and health, each with each
RECOVERABLE_LOST, MITIGATION = 0.5, 0.5  # DR 192(2)
OPERATIONAL_LIMIT, UNIT_LINKED_EXPENSES = 0.30, 0.25  # DR 204(1)
PREMIUM_CHARGE, GROWTH, PROVISION_CHARGE = 0.04, 1.2, 0.0045  # DR 204(3) and (4)
MCR_FACTORS = (0.037, -0.052, 0.007, 0.021, 0.0007)  # DR 251(1)
MCR_LOWEST, MCR_HIGHEST = 0.25, 0.45  # Dir 129(3), DR 248(2)
MCR_FLOOR_EUR = 4_000_000.0  # Dir 129(1)(d)(ii)


def equity(first: float, second: float) -> float:
    crossed = 2 * EQUITY_CORRELATION * first * second
    return float(np.sqrt(first**2 + crossed + second**2))


def market(interest: float, shares: float, spread: float, *, falling: bool, version: str) -> float:
    a, b = FALLING[version] if falling else (0.0, 0.0)
    crossed = a * interest * shares + b * interest * spread + EQUITY_SPREAD * shares * spread
    return float(np.sqrt(interest**2 + shares**2 + spread**2 + 2 * crossed))


def reinsurer_loss(recoverable: Array, without: Array, with_it: Array) -> Array:
    """The loss if the reinsurer defaults: half of what it owes and of half the relief it gives."""
    relief = np.maximum(without - with_it, 0.0)
    result: Array = np.maximum(RECOVERABLE_LOST * (recoverable + MITIGATION * relief), 0.0)
    return result


def default(exposures: Sequence[tuple[Array, float]], years: int) -> Array:
    """The capital for the default of the named counterparties: each has a loss and a
    probability (DR 200 and 201)."""
    total = np.sum([np.zeros(years), *(loss for loss, _ in exposures)], axis=0)
    chances = sorted({chance for _, chance in exposures if chance > 0})
    lost = {p: [loss for loss, chance in exposures if chance == p] for p in chances}
    variance = np.zeros(years)
    for p in chances:
        variance += 1.5 * p * (1 - p) / (2.5 - p) * np.sum([loss**2 for loss in lost[p]], axis=0)
        for q in chances:
            weight = p * (1 - p) * q * (1 - q) / (1.25 * (p + q) - p * q)
            variance += weight * np.sum(lost[p], axis=0) * np.sum(lost[q], axis=0)
    sigma = np.sqrt(variance)
    result: Array = np.where(
        sigma <= 0.07 * total, 3 * sigma, np.where(sigma <= 0.20 * total, 5 * sigma, total)
    )
    return result


def basic_requirement(
    market_risk: Array, default_risk: Array, life_risk: Array, health_risk: Array
) -> Array:
    crossed = market_risk * default_risk + market_risk * life_risk + default_risk * life_risk
    crossed = crossed + health_risk * (market_risk + default_risk + life_risk)
    squares = market_risk**2 + default_risk**2 + life_risk**2 + health_risk**2
    result: Array = np.sqrt(squares + 2 * MODULES * crossed)
    return result


def operational(
    basic: Array,
    premiums: Array,
    linked_premiums: Array,
    before: Array,
    linked_before: Array,
    provisions: Array,
    linked_provisions: Array,
    linked_expenses: Array,
) -> Array:
    """DR 204. `before` is the premium of the year before the last one."""
    grown = premiums - GROWTH * before - (linked_premiums - GROWTH * linked_before)
    on_premiums = PREMIUM_CHARGE * (premiums - linked_premiums + np.maximum(grown, 0.0))
    on_provisions = PROVISION_CHARGE * np.maximum(provisions - linked_provisions, 0.0)
    charge = np.minimum(OPERATIONAL_LIMIT * basic, np.maximum(on_premiums, on_provisions))
    result: Array = charge + UNIT_LINKED_EXPENSES * linked_expenses
    return result


def after_bonuses(loss: Array, participating: Array, share: float, bonuses: Array) -> Array:
    """A loss of the run when the insurer passes `share` of the participating loss on."""
    result: Array = loss - np.minimum(share * np.maximum(participating, 0.0), bonuses)
    return result


def bonus_relief(basic: Array, net_basic: Array, bonuses: Array) -> Array:
    result: Array = np.maximum(np.minimum(basic - net_basic, bonuses), 0.0)
    return result


def minimum_requirement(parts: Sequence[float], required: float, floor: float) -> dict[str, float]:
    """The MCR from the four provisions and the capital at risk, in the order of DR 251(1)."""
    linear = sum(f * max(part, 0.0) for f, part in zip(MCR_FACTORS, parts, strict=True))
    combined = min(max(linear, MCR_LOWEST * required), MCR_HIGHEST * required)
    return {
        "mcr_linear": linear,
        "mcr_combined": combined,
        "minimum_capital_requirement": max(combined, floor),
    }


def symmetric_adjustment(value: float, version: RuleVersion) -> float:
    limit = SYMMETRIC_LIMIT[version]
    if abs(value) > limit:
        raise ValueError(f"Symmetric_Adjustment must be between -{limit:.0%} and {limit:.0%}")
    return value
