"""Illustrative technical provisions: best estimate and cost-of-capital risk margin.

Float64 policy/month or group/month arrays only; no definition or configuration objects.
Amounts are signed as liabilities: outflows minus inflows. Reinsurance recoverables are the
reinsurer's expected recoveries less its premiums, an asset when positive.
"""

import numpy as np

from avk.model.measures.reductions import pv
from avk.model.measures.stress import Array, combine, cost_and_pv, operational


def best_estimate(grid: dict[str, Array], rates: Array) -> dict[str, Array]:
    """Gross best estimate and reinsurance recoverables at each month end.

    Claims and claim expenses fall at the month end; premiums, acquisition and maintenance
    expenses at the month start, as in the IFRS 17 measurement on the same cashflows, so on
    the same rates the gross best estimate equals the IFRS 17 current-rate BEL.
    """
    premium, claim = grid["premiums"], grid["claims"]
    expenses = grid["acquisition"] + grid["maintenance"]
    gross = pv(claim + grid["claim_expense"], rates) + pv(expenses - premium, rates, start=True)
    held = pv(grid["ri_premiums"] - grid["ri_recoveries"], rates)
    return {"gross_best_estimate": gross, "reinsurance_recoverables": -held}


def projected_capital(
    risks: Array,
    correlation: Array,
    floor: float,
    premiums: Array,
    bel: Array,
    premium_charge: float,
    bel_charge: float,
) -> dict[str, Array]:
    """One group's capital at each future month from its projected risk requirements.

    `risks` holds the group's requirement for each risk on its last axis. They combine with
    the correlation matrix (with the diversification floor); operational risk is the larger
    of the premium and best-estimate charges on the group's projected premiums and BEL.
    """
    combined = combine(risks, correlation, floor)
    op = operational(premiums, bel, premium_charge, bel_charge)
    return {
        "undiversified": risks.sum(axis=-1),
        "diversified": combined["diversified"],
        "combined": combined["combined"],
        "operational": op,
        "total": combined["combined"] + op,
    }


def risk_margin(
    capital: Array, rates: Array, annual_rate: float, loading: float
) -> dict[str, Array]:
    """Cost-of-capital margin at each month end, on the stress-capital convention.

    The capital held at the end of month `s` costs `annual_rate * loading / 12` of it, paid at
    that month end and discounted to the valuation date by the monthly rates of months 1 to
    `s`. The margin at the valuation date (index 0) therefore charges the capital projected
    for months 1 onwards; the valuation-date capital itself is not charged.
    """
    values = cost_and_pv(capital, rates, annual_rate, loading)
    return {
        "cost_of_capital": values["cost_of_capital"],
        "risk_margin": values["pv_cost_of_capital"],
    }


def allocate(total: float, weights: Array) -> Array:
    """Share `total` in proportion to nonnegative `weights` (nothing to share: zeros)."""
    weight = float(weights.sum())
    if weight <= 0:
        return np.zeros_like(weights)
    shares: Array = total * weights / weight
    return shares
