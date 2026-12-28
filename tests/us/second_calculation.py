"""Independent calculation of the reserves in docs/united-states.md."""

import math
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal
from typing import Literal


def _quarter(rate: Decimal, *, ties_up: bool) -> Decimal:
    step = Decimal("0.0025")
    units = rate / step
    lower = units.to_integral_value(rounding=ROUND_FLOOR)
    fraction = units - lower
    if fraction > Decimal("0.5") or (ties_up and fraction == Decimal("0.5")):
        lower += 1
    return lower * step


def statutory_rate(
    average_12: float, average_36: float, guarantee_years: int, previous: float | None = None
) -> float:
    if guarantee_years <= 10:
        weight = Decimal("0.50")
    elif guarantee_years <= 20:
        weight = Decimal("0.45")
    else:
        weight = Decimal("0.35")
    reference = min(Decimal(repr(average_12)), Decimal(repr(average_36)))
    base = Decimal("0.03")
    split = Decimal("0.09")
    rate = base + weight * (min(reference, split) - base)
    rate += weight / 2 * (max(reference, split) - split)
    rounded = _quarter(rate, ties_up=False)
    if previous is not None and abs(rounded - Decimal(repr(previous))) < Decimal("0.005"):
        return previous
    return float(rounded)


def term_rate(s: float) -> float:
    rate = Decimal(repr(s))
    scaled = _quarter(rate * Decimal("1.25"), ties_up=True)
    return float(min(rate + Decimal("0.015"), scaled))


def nonforfeiture_rate(s: float, floor: float) -> float:
    scaled = _quarter(Decimal(repr(s)) * Decimal("1.25"), ties_up=True)
    return max(float(scaled), floor)


@dataclass(frozen=True)
class Policy:
    product: Literal["term", "whole_life"]
    issue_age: int
    sum_assured: float
    annual_premium: float
    instalments_per_year: int
    completed_months: int
    rating: float = 1.0
    level_period: int | None = None
    expiry_age: int | None = None
    policy_fee: float = 0.0
    premium_years: int | None = None


@dataclass(frozen=True)
class Result:
    reserve_before_floors: float
    deferred_premium: float
    cost_of_insurance_floor: float
    cash_value: float
    npr: float
    ratio_level: float
    ratio_renewal: float
    terminal: tuple[float, ...]
    net_premium: tuple[float, ...]
    cash_values: tuple[float, ...]
    nonforfeiture_premium: float


# Year k uses index k - 1. Anniversary k uses index k, including issue at 0.
def _mortality(policy: Policy, q: Callable[[int], float], years: int) -> list[float]:
    rates = []
    for age in range(policy.issue_age, policy.issue_age + years):
        rates.append(min(1.0, policy.rating * q(age)))
    return rates


def _death_benefit(sa: float, i: float) -> float:
    if i == 0:
        return sa
    # i / (1 + i) is 1 - v without cancellation near zero.
    return sa * (i / (1 + i)) / math.log1p(i)


def _survival(rates: list[float], lapses: list[float]) -> list[float]:
    p = [1.0]
    for t in range(len(rates)):
        p.append(p[t] * (1 - rates[t]) * (1 - lapses[t]))
    return p


def _terminal(
    rates: list[float],
    lapses: list[float],
    p: list[float],
    net: list[float],
    v: float,
    b: float,
    maturity: float,
) -> tuple[float, ...]:
    """Sum future payments at issue, then condition on being in force at k."""
    years = len(rates)
    weights = []
    for t in range(years + 1):
        weights.append(v**t * p[t])

    values = []
    for k in range(years):
        if p[k] == 0:
            values.append(0.0)
            continue
        benefits = 0.0
        premiums = 0.0
        for t in range(k, years):
            benefits += weights[t] * rates[t] * b
            premiums += weights[t] * net[t]
        benefits += weights[years] * maturity
        values.append((benefits - premiums) / weights[k])
    values.append(maturity)

    # Check a separate backward calculation. Unreachable anniversaries have
    # no conditional value, and their prescribed zeros need not obey the recursion.
    backward = maturity
    for t in range(years - 1, -1, -1):
        backward = rates[t] * b - net[t] + v * (1 - rates[t]) * (1 - lapses[t]) * backward
        if p[t] == 0:
            continue
        tolerance = 1e-6 + 1e-9 * abs(values[t])
        if not abs(values[t] - backward) <= tolerance:
            raise AssertionError(f"V({t}) = {values[t]}, recursion gave {backward}")
    return tuple(values)


def _valuation(
    policy: Policy,
    rates: list[float],
    terminal: tuple[float, ...],
    net: list[float],
    ratio_level: float,
    ratio_renewal: float,
    cash_values: tuple[float, ...] = (),
    nonforfeiture_premium: float = 0.0,
) -> Result:
    months = policy.completed_months
    if not 0 <= months <= 12 * len(rates):
        raise ValueError("Completed months must be within the policy term")
    reserve = terminal[0]
    deferred = 0.0
    cost = 0.0
    cash = 0.0
    if months > 0:
        # An anniversary is month 12 of the year just completed.
        t, offset = divmod(months - 1, 12)
        m = offset + 1
        f = m / 12
        reserve = (1 - f) * (terminal[t] + net[t]) + f * terminal[t + 1]
        frequency = policy.instalments_per_year
        spacing = 12 / frequency
        deferred = net[t] * math.floor((12 - m) / spacing) / frequency
        cost = rates[t] * policy.sum_assured * ((-m) % spacing) / 12
        if cash_values:
            cash = (1 - f) * cash_values[t] + f * cash_values[t + 1]

    return Result(
        reserve_before_floors=reserve,
        deferred_premium=deferred,
        cost_of_insurance_floor=cost,
        cash_value=cash,
        npr=max(reserve, cost, cash),
        ratio_level=ratio_level,
        ratio_renewal=ratio_renewal,
        terminal=terminal,
        net_premium=tuple(net),
        cash_values=cash_values,
        nonforfeiture_premium=nonforfeiture_premium,
    )


def level_term(
    policy: Policy,
    q: Callable[[int], float],
    renewal_rate_per_1000: Callable[[int], float],
    i: float,
) -> Result:
    n = policy.level_period
    if policy.product != "term" or n is None or policy.expiry_age is None:
        raise ValueError("Level term requires a level period and an expiry age")
    years = policy.expiry_age - policy.issue_age
    if not 1 <= n <= years:
        raise ValueError("Level period must be within the policy term")
    sa = policy.sum_assured
    v = 1 / (1 + i)
    b = _death_benefit(sa, i)
    rates = _mortality(policy, q, years)
    gross = [policy.annual_premium] * n
    for t in range(n, years):
        renewal = renewal_rate_per_1000(policy.issue_age + t)
        gross.append(renewal * sa / 1000 + policy.policy_fee)

    lapses = [0.06] * (n - 1)
    if years == n:
        lapses.append(0.0)
    else:
        # A 400% increase makes the first renewal five times the level premium.
        lapses.append(
            0.80
            if gross[n] > 5 * gross[n - 1]
            or math.isclose(gross[n], 5 * gross[n - 1], rel_tol=1e-12)
            else 0.70
        )
        lapses.extend([0.10] * (years - n))
    p = _survival(rates, lapses)

    b1 = b2 = h1 = h2 = 0.0
    adjusted = []
    for k in range(1, years + 1):
        t = k - 1
        if k == 1:
            h = 0.0
        elif k <= 5:
            h = 0.9 * gross[t]
        else:
            h = gross[t]
        adjusted.append(h)
        weight = v**t * p[t]
        if k <= n:
            b1 += weight * rates[t] * b
            h1 += weight * h
        else:
            b2 += weight * rates[t] * b
            h2 += weight * h

    required = b1 + b2 + 0.0025 * sa
    if h1 + h2 == 0:
        raise ValueError("No surviving adjusted premiums to fund the term benefits")
    r1 = r2 = required / (h1 + h2)
    if r2 * h2 > 1.35 * b2:
        r2 = 1.35 * b2 / h2
        r1 = (required - r2 * h2) / h1

    net = []
    for t in range(years):
        net.append((r1 if t < n else r2) * adjusted[t])
    terminal = _terminal(rates, lapses, p, net, v, b, 0.0)
    return _valuation(policy, rates, terminal, net, r1, r2)


def _life_values(
    rates: list[float], p: list[float], v: float, death: float, sa: float, h: int
) -> tuple[float, float, float]:
    """Return benefits, the premium annuity and the annuity excluding year one."""
    benefits = annuity = later = 0.0
    for t in range(len(rates)):
        weight = v**t * p[t]
        benefits += weight * rates[t] * death
        if t < h:
            annuity += weight
            if t > 0:
                later += weight
    benefits += v ** len(rates) * p[-1] * sa
    return benefits, annuity, later


def _cash_values(
    rates: list[float], p: list[float], j: float, sa: float, h: int
) -> tuple[tuple[float, ...], float]:
    u = 1 / (1 + j)
    # Death is paid at year end for nonforfeiture.
    benefits, annuity, _ = _life_values(rates, p, u, u * sa, sa, h)
    nlp = benefits / annuity
    ap = (benefits + 0.01 * sa + 1.25 * min(nlp, 0.04 * sa)) / annuity
    values = [0.0] * len(rates) + [sa]
    uncut = sa
    for t in range(len(rates) - 1, -1, -1):
        premium = ap if t < h else 0.0
        uncut = u * rates[t] * sa - premium + u * (1 - rates[t]) * uncut
        values[t] = max(0.0, uncut)
    return tuple(values), ap


def whole_life(policy: Policy, q: Callable[[int], float], i: float, j: float) -> Result:
    years = 121 - policy.issue_age
    h = policy.premium_years if policy.premium_years is not None else years
    if policy.product != "whole_life" or not 1 <= h <= years:
        raise ValueError("Whole life requires a premium term ending by age 121")
    sa = policy.sum_assured
    v = 1 / (1 + i)
    b = _death_benefit(sa, i)
    rates = _mortality(policy, q, years)
    lapses = [0.0] * years
    p = _survival(rates, lapses)
    benefits, annuity, later = _life_values(rates, p, v, b, sa, h)
    first = rates[0] * b
    expense = 0.0
    if h > 1 and later > 0:
        older = rates[1:]
        older_p = _survival(older, lapses[1:])
        benefits19, annuity19, _ = _life_values(older, older_p, v, b, sa, 19)
        p19 = benefits19 / annuity19
        expense = max(0.0, min((benefits - first) / later, p19) - first)
    premium = (benefits + expense) / annuity
    net = [premium] * h + [0.0] * (years - h)
    terminal = _terminal(rates, lapses, p, net, v, b, sa)
    cash_values, ap = _cash_values(rates, p, j, sa, h)
    return _valuation(
        policy, rates, terminal, net, premium / policy.annual_premium, 0.0, cash_values, ap
    )
