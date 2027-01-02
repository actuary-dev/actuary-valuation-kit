"""VM-20 section 3.B.5 at the valuation date. Month indices count completed months."""

import math
from typing import NamedTuple

import numpy as np
from numba import njit

from avk.products.us_life.issue import Vector

NO_FACTORS = np.empty(0)


class Terms(NamedTuple):
    face: float
    increasing: bool
    years: int
    payments: int
    fee: float
    load: float
    growth: float
    rates: Vector
    factors: Vector = NO_FACTORS


@njit(cache=True)
def amount_at_risk(a: Terms, year: int, balance: float) -> float:
    account = max(balance, 0.0)
    risk = a.face if a.increasing else max(a.face - account, 0.0)
    if len(a.factors):
        risk = max(risk, (a.factors[year] - 1) * account)
    return float(risk)


@njit(cache=True)
def close(a: Terms, month: int, opening: float, premium: float) -> float:
    deposit = premium if month % 12 == 0 and month < 12 * a.payments else 0.0
    y = opening + deposit * (1 - a.load) - a.fee
    risk = amount_at_risk(a, month // 12, y)
    return float((y - risk * (a.rates[month // 12] / 12)) * a.growth)


@njit(cache=True)
def requirement(a: Terms, elapsed: int, premium: float) -> tuple[float, float]:
    """Unfloored first requirement and its decrease per extra dollar of annual premium."""
    amount = slope = 0.0
    for month in range(12 * a.years - 1, elapsed - 1, -1):
        c = a.rates[month // 12] / 12
        amount /= a.growth
        slope /= a.growth
        x, dx = amount, slope
        if a.increasing:
            amount += c * a.face
        elif amount < a.face:
            amount = (amount + c * a.face) / (1 + c)
            slope /= 1 + c
        if len(a.factors):
            # The higher charge gives the larger of the two inverse requirements.
            remaining = 1 - c * (a.factors[month // 12] - 1)
            if x / remaining > amount:
                amount = x / remaining
                slope = dx / remaining
        amount += a.fee
        if month % 12 == 0 and month < 12 * a.payments:
            amount -= premium * (1 - a.load)
            slope += 1 - a.load
        if amount <= 0 and month > elapsed:
            amount = slope = 0.0
    return amount, slope


@njit(cache=True)
def need(a: Terms, elapsed: int, premium: float) -> float:
    return max(0.0, requirement(a, elapsed, premium)[0])


@njit(cache=True)
def level_premium(a: Terms) -> float:
    """Each backward step is increasing and convex in the next requirement.
    The tangent root from below is exact on a linear segment. Crossing a kink
    gives a new lower bound. The cost without deposits bounds the root above.
    """
    amount, slope = requirement(a, 0, 0.0)
    high = amount / (1 - a.load)
    low = 0.0
    while high - low > 1e-14 * high:
        trial = low + amount / slope
        if trial >= high:
            return high
        if trial <= low:
            return math.nextafter(low, high)
        amount, slope = requirement(a, 0, trial)
        if amount <= 0:
            return trial
        low = trial
    return high


@njit(cache=True)
def benefits(
    a: Terms,
    q: Vector,
    interest: float,
    lapse: float,
    elapsed: int,
    opening: float,
    premium: float,
    guaranteed: bool,
    guarantee_years: int = 0,
) -> float:
    """U or W. Condition the first year's deaths and survival on being alive at D."""
    force = math.log1p(interest)
    unit = -math.expm1(-force / 12) / force if force else 1 / 12
    discount = math.exp(-force / 12)
    total = 0.0
    weight = 1.0
    account = opening
    for year in range(elapsed // 12, guarantee_years or a.years):
        first = elapsed % 12 if year == elapsed // 12 else 0
        weight /= 1 - q[year] * first / 12
        for j in range(first, 12):
            benefit = a.face
            if not guaranteed or len(a.factors):
                account = max(0.0, close(a, year * 12 + j, account, premium))
                option = a.face + account if a.increasing else max(a.face, account)
                minimum = a.factors[year] * account if len(a.factors) else 0.0
                # U covers face plus only the extra claim caused by the minimum.
                if guaranteed:
                    benefit += max(0.0, minimum - option)
                else:
                    benefit = max(option, minimum)
            total += weight * q[year] * unit * benefit
            weight *= discount
        weight *= (1 - q[year]) * (1 - lapse)
    return total if guaranteed else total + weight * account


@njit(cache=True)
def allowance(
    a: Terms,
    q: Vector,
    interest: float,
    lapse: float,
    elapsed: int,
    premium: float,
    issue_value: float,
) -> tuple[float, float, float]:
    """Expense allowance, remaining net premiums and ratio at issue."""
    t = (elapsed + 11) // 12
    annuity = np.zeros(a.payments + 1)
    for k in range(a.payments - 1, -1, -1):
        annuity[k] = 1 + (1 - q[k]) * (1 - lapse) / (1 + interest) * annuity[k + 1]
    if not premium:
        return 0.0, 0.0, 0.0
    ratio = issue_value / (premium * annuity[0])
    if t >= a.payments:
        return 0.0, 0.0, ratio
    remaining = annuity[t]
    m = elapsed % 12
    if m:
        death = q[t - 1]
        remaining *= (
            (1 - death) * (1 - lapse) * (1 + interest) ** ((m - 12) / 12) / (1 - death * m / 12)
        )
    c = 0.0
    for w in range(1, min(t, 5)):
        c += 1 / annuity[w]
    expense = ratio * remaining * ((premium + 0.0025 * a.face) / annuity[0] + 0.10 * premium * c)
    return expense, ratio * premium * remaining, ratio


@njit(cache=True)
def reserve(
    g: Terms,
    contract: Terms,
    q: Vector,
    i: float,
    s: float,
    d: int,
    paid: float,
    account: float,
    charge: float,
) -> tuple[float, ...]:
    """Both prospective values and the two independent floors."""
    g2 = level_premium(contract)
    f = need(contract, d, g2)
    r = min(account / f, 1.0) if f else 1.0
    w0 = benefits(contract, q, s, 0.0, 0, 0.0, g2, False)
    e2, net, ratio2 = allowance(contract, q, s, 0.0, d, g2, w0)
    w = benefits(contract, q, s, 0.0, d, max(account, f), g2, False)
    without = r * (w - net - e2)

    premium = level_premium(g)
    full = need(g, d, 0.0)
    level = 0.0
    for month in range(min(d, 12 * g.years)):
        level = close(g, month, level, premium)
    # Forward and backward accumulation of a paid-up account can differ by roundoff.
    if d > 12 * (g.payments - 1) and level < full:
        level = full
    gap = (
        min(1.0, max(0.0, (full - paid) / (full - level)))
        if full > level
        else (1.0 if full - paid >= 0.005 else 0.0)
    )
    lapse = 0.01 * gap + 0.005 * (1 - gap) * r
    funding = min(paid / full, 1.0) if full else 1.0
    # The guarantee balance tests funding. Only the policy account can raise a claim.
    u0 = benefits(contract, q, i, 0.01, 0, 0.0, premium, True, g.years)
    e, _, ratio = allowance(g, q, i, 0.01, d, premium, u0)
    u = benefits(contract, q, i, lapse, d, account, premium, True, g.years)
    with_guarantee = funding * u - e
    before = max(with_guarantee, without) if d < 12 * g.years else without
    cost = 0.0
    if d < 12 * contract.years:
        cost = q[d // 12] / 12 * amount_at_risk(contract, d // 12, account)
    cash = account * (1 - charge)
    return (
        with_guarantee,
        without,
        funding,
        gap,
        lapse,
        r,
        f,
        full,
        level,
        premium,
        g2,
        cost,
        cash,
        ratio,
        ratio2,
        u,
        w,
        e,
        e2,
        net,
        before,
        max(before, cost, cash),
    )
