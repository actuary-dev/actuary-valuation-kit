"""Independent monthly projection of the products in docs/united-states.md."""

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Literal


@dataclass(frozen=True)
class Policy:
    product: Literal["term", "whole_life"]
    policy_number: str
    policy_start_date: date
    issue_age: int
    gender: Literal["M", "F"]
    smoking_status: Literal["NS", "S"]
    sum_assured: float
    annual_premium: float
    instalments_per_year: int
    policy_term: int
    premium_years: int
    distribution_channel: str
    completed_months: int
    level_period: int | None = None
    rating: float = 1.0
    policy_fee: float = 0.0


@dataclass(frozen=True)
class Assumptions:
    """Functions for this policy's class and channel. Table rows start at one."""

    mortality: Callable[[int], float]
    lapse: Callable[[int], float]
    extra_lapse: Callable[[int], float]
    extra_lapse_rows: int
    mortality_factor: Callable[[int], float]
    mortality_factor_rows: int
    commission: Callable[[int], float]
    commission_rows: int
    instalment_factor: float
    renewal_rate_per_1000: Callable[[int], float]
    roi: Callable[[int], float]
    vroi: Callable[[int], float]
    cash_value: Callable[[int], float]
    initial_fixed: float = 0.0
    initial_premium_share: float = 0.0
    initial_sum_assured_share: float = 0.0
    renewal_fixed: float = 0.0
    renewal_premium_share: float = 0.0
    claim_expense_share: float = 0.0
    inflation: float = 0.0
    mortality_margin: float = 0.0
    lapse_margin: float = 0.0
    expense_margin: float = 0.0


@dataclass
class Projection:
    """Index zero is the first month after the valuation date."""

    lives_start: list[float] = field(default_factory=list)
    lives_end: list[float] = field(default_factory=list)
    deaths: list[float] = field(default_factory=list)
    lapses: list[float] = field(default_factory=list)
    maturities: list[float] = field(default_factory=list)
    premiums: list[float] = field(default_factory=list)
    commissions: list[float] = field(default_factory=list)
    initial_expense: list[float] = field(default_factory=list)
    renewal_expenses: list[float] = field(default_factory=list)
    claim_expenses: list[float] = field(default_factory=list)
    death_benefits: list[float] = field(default_factory=list)
    surrender_benefits: list[float] = field(default_factory=list)
    maturity_benefits: list[float] = field(default_factory=list)
    net_outgo: list[float] = field(default_factory=list)
    opening_value: float = 0.0  # positive or negative
    opening_reserve: float = 0.0


def _gross_premium_value(result: Projection, growth: list[float]) -> float:
    payments = []
    discount = 1.0
    for t in range(len(growth)):
        discount /= growth[t]
        payments.append(discount * result.net_outgo[t])
    forward = math.fsum(payments)

    # Work back from the payments themselves, with claims at the end of the month.
    backward = 0.0
    for t in range(len(growth) - 1, -1, -1):
        backward += result.death_benefits[t] + result.surrender_benefits[t]
        backward += result.maturity_benefits[t] + result.claim_expenses[t]
        backward /= growth[t]
        backward += result.initial_expense[t] + result.renewal_expenses[t]
        backward += result.commissions[t] - result.premiums[t]

    tolerance = 1e-6 + 1e-9 * abs(forward)
    if not abs(forward - backward) <= tolerance:
        raise AssertionError(f"Discounted net outgo = {forward}, recursion gave {backward}")
    return forward


def _check_policy(policy: Policy) -> None:
    n = policy.level_period
    if policy.product == "term":
        if n is None or not 1 <= n <= policy.policy_term:
            raise ValueError("Level period must be within the policy term")
        if policy.premium_years != policy.policy_term:
            raise ValueError("Term premiums must run to expiry")
    elif policy.product == "whole_life":
        if policy.policy_term != 121 - policy.issue_age or n is not None:
            raise ValueError("Whole life must end at age 121 and have no level period")
    else:
        raise ValueError("Unknown product")
    if not 1 <= policy.premium_years <= policy.policy_term:
        raise ValueError("Premium term must be within the policy term")
    if not 0 <= policy.completed_months <= 12 * policy.policy_term:
        raise ValueError("Completed months must be within the policy term")
    if policy.instalments_per_year not in (1, 2, 3, 4, 6, 12):
        raise ValueError("Invalid number of instalments per year")


def project(
    policy: Policy, assumptions: Assumptions, basis: Literal["reserving", "be"]
) -> Projection:
    _check_policy(policy)
    completed = policy.completed_months
    n = policy.level_period
    lives = 1.0
    force_lapse = False
    if basis == "reserving" and n is not None:
        # Start a fresh life at renewal (or today), keeping the valuation clock for
        # inflation and interest. The level years cannot offset a renewal profit.
        start = max(12 * n, completed)
        if start < 12 * policy.policy_term:
            _, value = _project(policy, assumptions, basis, start, 1.0, False)
            if value < 0:
                if completed >= 12 * n:
                    lives = 0.0
                else:
                    force_lapse = True

    result, value = _project(policy, assumptions, basis, completed, lives, force_lapse)
    result.opening_value = value
    result.opening_reserve = max(0.0, value)
    return result


def _project(
    policy: Policy,
    assumptions: Assumptions,
    basis: Literal["reserving", "be"],
    completed: int,
    lives: float,
    force_lapse: bool,
) -> tuple[Projection, float]:
    a = assumptions
    if basis == "reserving":
        interest = a.vroi
        mortality_margin = a.mortality_margin
        lapse_margin = a.lapse_margin
        expense_margin = a.expense_margin
    elif basis == "be":
        interest = a.roi
        mortality_margin = lapse_margin = expense_margin = 0.0
    else:
        raise ValueError("Basis must be reserving or be")

    n = policy.level_period
    months = 12 * policy.policy_term
    frequency = policy.instalments_per_year
    spacing = 12 // frequency
    sa = policy.sum_assured
    result = Projection()
    growth = []

    for month in range(completed + 1, months + 1):
        t = month - policy.completed_months
        k = (month - 1) // 12 + 1
        age = policy.issue_age + k - 1
        result.lives_start.append(lives)

        annual = policy.annual_premium if k <= policy.premium_years else 0.0
        q = a.mortality(age) * policy.rating
        if n is not None and k > n:
            annual = a.renewal_rate_per_1000(age) * sa / 1000 + policy.policy_fee
            q *= a.mortality_factor(min(k - n, a.mortality_factor_rows))

        premium = 0.0
        if (month - 1) % spacing == 0:
            premium = lives * annual * a.instalment_factor
        commission = premium * a.commission(min(k, a.commission_rows))
        initial = renewal = 0.0
        if month == 1:
            initial = a.initial_fixed + a.initial_premium_share * annual
            initial += a.initial_sum_assured_share * sa
        elif k >= 2:
            yearly = a.renewal_fixed + a.renewal_premium_share * annual
            inflation = (1 + a.inflation) ** ((t - 1) / 12)
            renewal = lives * yearly / 12 * inflation * (1 + expense_margin)

        q = min(1.0, q * (1 + mortality_margin))
        deaths = lives * (1 - (1 - q) ** (1 / 12))
        lives -= deaths
        lapses = maturities = 0.0
        if month == months:
            maturities = lives
            lives = 0.0
        elif month % spacing == 0:
            rate = min(1.0, a.lapse(k) * (1 + lapse_margin))
            extra = 0.0
            if n is not None and k >= n and month % 12 == 0:
                extra = a.extra_lapse(min(k - n + 1, a.extra_lapse_rows))
                if force_lapse and k == n:
                    extra = 1.0
            w = 1 - (1 - rate) ** (1 / frequency) * (1 - extra)
            lapses = lives * w
            lives -= lapses

        death = deaths * sa
        surrender = maturity = 0.0
        if policy.product == "whole_life":
            if lapses:
                surrender = lapses * a.cash_value(month)
            maturity = maturities * sa
        claim = (death + maturity) * a.claim_expense_share
        start = commission + initial + renewal - premium
        end = death + surrender + maturity + claim
        annual_interest = interest((t - 1) // 12 + 1)
        growth.append((1 + annual_interest) ** (1 / 12))

        result.lives_end.append(lives)
        result.deaths.append(deaths)
        result.lapses.append(lapses)
        result.maturities.append(maturities)
        result.premiums.append(premium)
        result.commissions.append(commission)
        result.initial_expense.append(initial)
        result.renewal_expenses.append(renewal)
        result.claim_expenses.append(claim)
        result.death_benefits.append(death)
        result.surrender_benefits.append(surrender)
        result.maturity_benefits.append(maturity)
        result.net_outgo.append(start * growth[-1] + end)

    return result, _gross_premium_value(result, growth)
