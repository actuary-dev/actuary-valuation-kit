"""Independent group reserves from docs/united-states.md."""

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from tests.us.second_calculation import Policy, _death_benefit, _life_values, _mortality, _survival


def _yearly(coupon: float) -> float:
    return (1 + coupon / 2) ** 2 - 1


def earned_rates(
    coupon_n: list[float], starting_yield: float, years: int, spread: float, months: int
) -> list[float]:
    """Coupon indices are times from zero. The first earned rate is for month one."""
    if not 1 <= years <= 30:
        raise ValueError("Asset term must be from 1 to 30 years")
    parts = 12 * years
    portfolio = [starting_yield] * parts
    rates = []
    for t in range(1, months + 1):
        if t >= 2:
            portfolio[(t - 2) % parts] = _yearly(coupon_n[t - 1]) + spread
        rates.append(math.fsum(portfolio) / parts)
    return rates


@dataclass(frozen=True)
class Cashflows:
    """Index zero is month one. Benefits exclude claim expenses."""

    start: list[float]
    end: list[float]
    benefits: list[float]

    def __post_init__(self) -> None:
        if not len(self.start) == len(self.end) == len(self.benefits):
            raise ValueError("Cashflows must cover the same months")


def _growth(rate: float) -> float:
    return (1 + rate) ** (1 / 12)


def path_value(cashflows: Cashflows, rates: list[float]) -> float:
    discount = 1.0
    payments = []
    months = len(cashflows.start)
    for t in range(months):
        payments.append(discount * cashflows.start[t])
        discount /= _growth(rates[t])
        payments.append(discount * cashflows.end[t])
    forward = math.fsum(payments)

    backward = 0.0
    for t in range(months - 1, -1, -1):
        backward = cashflows.start[t] + (cashflows.end[t] + backward) / _growth(rates[t])
    tolerance = 1e-6 + 1e-9 * abs(forward)
    if not abs(forward - backward) <= tolerance:
        raise AssertionError(f"Discounted cashflows = {forward}, recursion gave {backward}")
    return forward


def benefit_value(cashflows: Cashflows, rates: list[float]) -> float:
    discount = 1.0
    payments = []
    for t, benefit in enumerate(cashflows.benefits):
        discount /= _growth(rates[t])
        payments.append(discount * benefit)
    return math.fsum(payments)


def exclusion_ratio(values: dict[int, float], benefits_on_baseline: float) -> float | None:
    if benefits_on_baseline <= 0:
        return None
    # The same interest maintenance reserve cancels from the two values.
    other = max(value for scenario, value in values.items() if scenario != 9)
    return (other - values[9]) / benefits_on_baseline


def scenario_reserve(
    cashflows: Cashflows, rates: list[float], coupon_1: list[float], starting_assets: float
) -> float:
    months = len(cashflows.start)
    years = (months + 11) // 12
    assets = starting_assets
    discount = 1.0
    largest = -assets  # Include time zero, even when there is no shortage.
    for year in range(years):
        first = 12 * year
        discount /= 1 + 1.05 * _yearly(coupon_1[first])
        for t in range(first, first + 12):
            start = cashflows.start[t] if t < months else 0.0
            end = cashflows.end[t] if t < months else 0.0
            assets = (assets - start) * _growth(rates[t]) - end
        largest = max(largest, -assets * discount)
    return starting_assets + largest


def worst_average(reserves: list[float]) -> float:
    if not reserves:
        raise ValueError("At least one scenario is required")
    ordered = sorted(reserves, reverse=True)
    whole, tenths = divmod(3 * len(ordered), 10)
    worst = ordered[:whole]
    if tenths:
        worst.append(ordered[whole] * tenths / 10)
    return math.fsum(worst) / (whole + tenths / 10)


def solved_assets(function: Callable[[float], float], high: float) -> float:
    """Bisect the difference between the worst average and starting assets."""
    # The time-zero observation makes every scenario reserve nonnegative.
    low = 0.0
    if function(low) == 0:
        return low
    if not 0 < high < math.inf:
        raise ValueError("Expected a positive finite starting bound")
    while function(high) > high:
        high *= 2
        if not math.isfinite(high):
            raise ValueError("Could not bracket the starting assets")
    while high - low > 1e-10 * high:
        middle = low + (high - low) / 2
        if function(middle) > middle:
            low = middle
        else:
            high = middle
    return low + (high - low) / 2


def inside_range(assets_less_imr: float, stochastic: float, npr_less_deferred: float) -> bool:
    lower = (0.98 if stochastic >= 0 else 1.02) * stochastic
    upper = max(1.02 * stochastic, npr_less_deferred, 0.0)
    return lower <= assets_less_imr <= upper


@dataclass(frozen=True)
class NetPremiumPolicy:
    """Both functions take attained age, before the policy rating and cap.

    Own mortality already includes the prudent mortality margin.
    """

    policy: Policy
    statutory_rate: float
    prescribed_mortality: Callable[[int], float]
    own_mortality: Callable[[int], float]


@dataclass(frozen=True)
class NetPremiumTest:
    net_premiums: float
    gross_premiums: float
    prescribed_claims: float
    own_claims: float
    mortality: Literal["prescribed", "own"]
    passes: bool


def _later_claims(item: NetPremiumPolicy, mortality: Callable[[int], float]) -> float:
    policy = item.policy
    first_age = policy.issue_age + policy.completed_months // 12
    death = _death_benefit(policy.sum_assured, item.statutory_rate)
    v = 1 / (1 + item.statutory_rate)
    survival = 1.0
    claims = []
    for j, age in enumerate(range(first_age, 121)):
        q = min(1.0, policy.rating * mortality(age))
        claims.append(survival * q * death * v**j)
        survival *= 1 - q
    return math.fsum(claims)


def _modified_premium(
    item: NetPremiumPolicy, mortality: Callable[[int], float], years: int
) -> float:
    """Calculate P at issue without needing a cash value rate or a gross premium ratio."""
    policy = item.policy
    sa = policy.sum_assured
    v = 1 / (1 + item.statutory_rate)
    death = _death_benefit(sa, item.statutory_rate)
    rates = _mortality(policy, mortality, 121 - policy.issue_age)
    survival = _survival(rates, [0.0] * len(rates))
    benefits, annuity, later = _life_values(rates, survival, v, death, sa, years)
    allowance = 0.0
    if later > 0:
        first = rates[0] * death
        older = rates[1:]
        older_survival = _survival(older, [0.0] * len(older))
        b19, a19, _ = _life_values(older, older_survival, v, death, sa, 19)
        allowance = max(0.0, min((benefits - first) / later, b19 / a19) - first)
    return (benefits + allowance) / annuity


def net_premium_test(policies: list[NetPremiumPolicy]) -> NetPremiumTest:
    if any(item.policy.product != "whole_life" for item in policies):
        raise ValueError("Only whole life can use the net premium test")
    prescribed = math.fsum(_later_claims(item, item.prescribed_mortality) for item in policies)
    own = math.fsum(_later_claims(item, item.own_mortality) for item in policies)

    net = []
    gross = []
    for item in policies:
        policy = item.policy
        years = policy.premium_years
        if years is None:
            years = 121 - policy.issue_age
        remaining = max(0, years - (policy.completed_months + 11) // 12)
        if remaining == 0:
            continue
        mortality = item.own_mortality if own > prescribed else item.prescribed_mortality
        net.append(remaining * _modified_premium(item, mortality, years))
        gross.append(remaining * policy.annual_premium)

    net_sum = math.fsum(net)
    gross_sum = math.fsum(gross)
    return NetPremiumTest(
        net_premiums=net_sum,
        gross_premiums=gross_sum,
        prescribed_claims=prescribed,
        own_claims=own,
        mortality="own" if own > prescribed else "prescribed",
        passes=net_sum <= gross_sum,
    )


def minimum_reserve(
    npr: float, deferred: float, deterministic: float, stochastic: float | None, exclude: bool
) -> float:
    if exclude and stochastic is None:
        return npr
    model = deterministic if stochastic is None else max(deterministic, stochastic)
    return npr + max(0.0, model - (npr - deferred))
