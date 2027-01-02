"""Independent annuity calculations from docs/united-states.md. Index zero is month one."""

import math
from collections.abc import Callable
from dataclasses import dataclass, field, fields, replace
from datetime import date
from typing import Literal

from tests.us.second_vm20 import earned_rates, worst_average


@dataclass(frozen=True)
class FixedAnnuity:
    issue_year: int
    issue_quarter: int
    issue_age: int
    completed_months: int  # D
    account_value: float
    credited_rate: float
    minimum_rate: float
    guarantee_years: int
    contract_years: int


@dataclass(frozen=True)
class IncomeAnnuity:
    issue_year: int
    issue_quarter: int
    issue_age: int
    completed_months: int  # D
    monthly_income: float
    guarantee_months: int
    in_advance: bool
    alive: bool


type Table = Callable[[int], float]
type Letter = Literal["A", "B", "C", "D"]


def _zero(index: int) -> float:
    return 0.0


@dataclass(frozen=True)
class Assumptions:
    """Defaults are illustrative. Select mortality tables for the annuitant's sex."""

    roi: list[float] = field(default_factory=list)
    own_mortality: Table = _zero
    valuation_mortality: Table = _zero
    improvement_scale: Table = _zero
    valuation_mortality_year: int = 0
    mortality_margin: float = 0.0
    future_mortality_improvement: float = 0.0
    annuity_terminal_age: int = 120
    surrender_rate: Table = _zero
    surrender_charge: Table = _zero
    guarantee_end_surrenders_us_fixed_annuity: Table = _zero
    added: float = 0.0
    factor: float = 1.0
    largest_decrease: float = 1.0
    surrender_margin: float = 0.0
    crediting_spread: float = 0.0
    rate_threshold: float = 0.0
    charge_deterrent: float = 0.0
    rate_response: float = 0.0
    surrender_rate_maximum: float = 1.0
    maintenance_expense: float = 0.0
    account_expense: float = 0.0
    expense_per_payment: float = 0.0
    inflation: float = 0.0
    expense_margin: float = 0.0
    # Fixed rates by issue year and guarantee years, income rates by year, quarter and letter.
    us_fixed_annuity_valuation_rates: Callable[[int, int], float] = lambda year, years: 0.0
    us_income_annuity_valuation_rates: Callable[[int, int, Letter], float] = (
        lambda year, quarter, letter: 0.0
    )
    starting_yield: float = 0.0
    asset_years: int = 1
    spread: float = 0.0
    alternative_spread: float | None = None
    principle_based_from: date = date(2029, 1, 1)
    exclusion_test: bool = False
    single_scenario_products: tuple[str, ...] = ()
    aggregate: bool = False


def scenario_rates(
    a: Assumptions, coupon_n: list[float], months: int
) -> tuple[Assumptions, list[float]]:
    """Return monthly new money rates in the assumptions and portfolio growth factors g(t)."""
    earned = earned_rates(coupon_n, a.starting_yield, a.asset_years, a.spread, months)
    roi = []
    for t in range(months):
        annual = (1 + coupon_n[t] / 2) ** 2 - 1 + a.spread
        roi.append((1 + annual) ** (1 / 12) - 1)
    return replace(a, roi=roi), [(1 + rate) ** (1 / 12) for rate in earned]


@dataclass
class Projection:
    contracts_start: list[float]
    contracts_end: list[float]
    living_start: list[float]
    living_end: list[float]
    guarantee_only_start: list[float]
    guarantee_only_end: list[float]
    deaths: list[float]
    surrenders: list[float]
    ends: list[float]
    credited_rate: list[float]
    account: list[float]
    death_benefits: list[float]
    surrender_benefits: list[float]
    maturity_benefits: list[float]
    expenses: list[float]
    income_payments: list[float]
    start: list[float]
    end: list[float]

    @classmethod
    def empty(cls, months: int) -> "Projection":
        return cls(**{item.name: [0.0] * months for item in fields(cls)})


def _mortality(a: Assumptions, age: int, t: int) -> float:
    annual = min(1.0, a.own_mortality(age) * (1 + a.mortality_margin))
    annual = min(1.0, annual * (1 - a.future_mortality_improvement) ** ((t - 1) // 12))
    return 1 - (1 - annual) ** (1 / 12)


def _charge(p: FixedAnnuity, a: Assumptions, m: int) -> float:
    if m >= 12 * p.guarantee_years:
        return 0.0
    return a.surrender_charge(max(1, (m + 11) // 12))


def _withdrawal(
    p: FixedAnnuity, a: Assumptions, m: int, new_rate: float, credited: float, charge: float
) -> float:
    if m == 12 * p.contract_years:
        return 0.0
    table = a.surrender_rate((m + 11) // 12)
    base = min(1.0, max(0.0, table - a.largest_decrease, (table + a.added) * a.factor))
    excess = max(0.0, new_rate - credited - a.rate_threshold)
    hold = max(0.0, 1 - a.charge_deterrent * charge)
    annual = min(
        a.surrender_rate_maximum,
        base * (1 + a.surrender_margin) + a.rate_response * excess * hold,
    )
    stay = (1 - annual) ** (1 / 12)
    if m == 12 * p.guarantee_years:
        stay *= 1 - a.guarantee_end_surrenders_us_fixed_annuity(p.guarantee_years)
    return 1 - stay


def project_fixed(p: FixedAnnuity, a: Assumptions, months: int | None = None) -> Projection:
    remaining = max(0, 12 * p.contract_years - p.completed_months)
    out = Projection.empty(remaining if months is None else months)
    account = p.account_value
    credited = p.credited_rate
    living = 1.0
    for j in range(min(len(out.start), remaining)):
        m = p.completed_months + j + 1
        age = p.issue_age + (m - 1) // 12
        new_rate = (1 + a.roi[j]) ** 12 - 1
        if m > 12 * p.guarantee_years and (m - 1) % 12 == 0:
            credited = max(p.minimum_rate, new_rate - a.crediting_spread)
        out.credited_rate[j] = credited
        out.contracts_start[j] = out.living_start[j] = living
        maintenance = a.maintenance_expense * (1 + a.inflation) ** (j / 12)
        expense = maintenance + a.account_expense * account
        out.start[j] = out.expenses[j] = living * expense * (1 + a.expense_margin) / 12

        account *= (1 + credited) ** (1 / 12)
        out.account[j] = account
        charge = _charge(p, a, m)
        out.deaths[j] = living * _mortality(a, age, j + 1)
        living -= out.deaths[j]
        out.surrenders[j] = living * _withdrawal(p, a, m, new_rate, credited, charge)
        living -= out.surrenders[j]
        if m == 12 * p.contract_years:
            out.ends[j] = living
            living = 0.0
        out.contracts_end[j] = out.living_end[j] = living
        out.death_benefits[j] = out.deaths[j] * account
        out.surrender_benefits[j] = out.surrenders[j] * account * (1 - charge)
        out.maturity_benefits[j] = out.ends[j] * account
        out.end[j] = out.death_benefits[j] + out.surrender_benefits[j] + out.maturity_benefits[j]
    return out


def _terminal(p: IncomeAnnuity, a: Assumptions) -> int:
    return (a.annuity_terminal_age - p.issue_age) * 12


def project_income(p: IncomeAnnuity, a: Assumptions, months: int | None = None) -> Projection:
    """Deaths count lives lost even if guaranteed payments continue.

    Ends count expiring guarantee-only contracts and terminal survivors leaving the contract.
    """
    terminal = _terminal(p, a)
    last = max(p.guarantee_months, terminal if p.alive else 0)
    if months is None:
        months = max(0, last - p.completed_months)
    out = Projection.empty(months)
    living = float(p.alive and p.completed_months < terminal)
    certain = 1 - living if p.completed_months < p.guarantee_months else 0.0
    for j in range(months):
        if living + certain == 0:
            break
        m = p.completed_months + j + 1
        out.living_start[j] = living
        out.guarantee_only_start[j] = certain
        out.contracts_start[j] = living + certain
        if living:
            age = p.issue_age + (m - 1) // 12
            out.deaths[j] = living * _mortality(a, age, j + 1)
            living -= out.deaths[j]
        survivors = living
        if m == terminal:
            if m >= p.guarantee_months:
                out.ends[j] += living
            living = 0.0

        if p.in_advance or m <= p.guarantee_months:
            paid = out.contracts_start[j]
        else:
            paid = survivors
        out.income_payments[j] = paid * p.monthly_income
        cost = a.expense_per_payment * (1 + a.inflation) ** (j / 12)
        out.expenses[j] = paid * cost * (1 + a.expense_margin)
        payments = out.start if p.in_advance else out.end
        payments[j] = out.income_payments[j] + out.expenses[j]

        if m < p.guarantee_months:
            certain = out.contracts_start[j] - living
        else:
            out.ends[j] += certain
            certain = 0.0
        out.living_end[j] = living
        out.guarantee_only_end[j] = certain
        out.contracts_end[j] = living + certain
    return out


def valuation_letter(guarantee_months: int, age: int) -> Letter:
    years = (guarantee_months + 6) // 12
    if years > 15 or age < 70:
        return "D"
    if years > 10 or age < 80:
        return "C"
    if years > 5 or age < 90:
        return "B"
    return "A"


def _monthly_survival(p: FixedAnnuity | IncomeAnnuity, a: Assumptions, m: int) -> float:
    elapsed = (m - 1) // 12
    age = p.issue_age + elapsed
    years = p.issue_year + elapsed - a.valuation_mortality_year
    annual = a.valuation_mortality(age) * (1 - a.improvement_scale(age)) ** years
    millionths = math.floor(1_000_000 * annual + 0.5)
    return (1 - min(1.0, millionths / 1_000_000)) ** (1 / 12)


def formula_reserve_fixed(
    p: FixedAnnuity,
    a: Assumptions,
    t: int = 0,
    account: float | None = None,
    credited_rate: float | None = None,
    contracts: float = 1.0,
) -> float:
    """Value at the end of step t. Supply A(t), c(t) and the remaining count at later steps."""
    now = p.completed_months + t
    if now >= 12 * p.contract_years or contracts == 0:
        return 0.0
    if t and (account is None or credited_rate is None):
        raise ValueError("A later valuation needs the current account and credited rate")
    balance = p.account_value if account is None else account
    declared = p.credited_rate if credited_rate is None else credited_rate
    i = a.us_fixed_annuity_valuation_rates(p.issue_year, p.guarantee_years)
    v = (1 + i) ** (-1 / 12)
    locked_until = max(12 * p.guarantee_years, 12 * ((now + 11) // 12))
    best = balance * (1 - _charge(p, a, now))
    survival = discount = 1.0
    deaths_pv = 0.0
    for m in range(now + 1, 12 * p.contract_years + 1):
        rate = declared if m <= locked_until else p.minimum_rate
        balance *= (1 + rate) ** (1 / 12)
        discount *= v
        stay = _monthly_survival(p, a, m)
        deaths_pv += survival * (1 - stay) * balance * discount
        survival *= stay
        if m % 12 == 0:
            fraction = 1.0 if m == 12 * p.contract_years else 1 - _charge(p, a, m)
            exit_pv = survival * balance * fraction * discount
            best = max(best, deaths_pv + exit_pv)
    return contracts * best


def formula_reserve_income(
    p: IncomeAnnuity,
    a: Assumptions,
    t: int = 0,
    living: float | None = None,
    guarantee_only: float | None = None,
) -> float:
    """For later steps supply both counts at the end of t, before the next payment."""
    now = p.completed_months + t
    terminal = _terminal(p, a)
    if t and (living is None or guarantee_only is None):
        raise ValueError("A later valuation needs both income states")
    if living is None:
        living = float(p.alive and now < terminal)
    if guarantee_only is None:
        guarantee_only = 1 - living if now < p.guarantee_months else 0.0
    letter = valuation_letter(p.guarantee_months, p.issue_age)
    i = a.us_income_annuity_valuation_rates(p.issue_year, p.issue_quarter, letter)
    v = (1 + i) ** (-1 / 12)
    guaranteed = living + guarantee_only
    discount = 1.0 if p.in_advance else v
    value = 0.0
    last = max(p.guarantee_months, terminal if living else 0)
    for m in range(now + 1, last + 1):
        before = living
        if m > terminal:
            before = living = 0.0
        elif living:
            living *= _monthly_survival(p, a, m)
        if m <= p.guarantee_months:
            paid = guaranteed
        else:
            paid = before if p.in_advance else living
        value += discount * paid * p.monthly_income
        discount *= v
    return value


def scenario_reserve(
    start: list[float], end: list[float], growth: list[float], surrender_value: float
) -> float:
    """Growth contains monthly factors. Pad a partial final year with zero cashflows."""
    if len(start) != len(end) or len(growth) < len(start):
        raise ValueError("Both outgo lists and growth must cover the projection")
    best = max(0.0, surrender_value)
    value = 0.0
    assets = 1.0
    for j in range(len(start)):
        value += start[j] / assets
        assets *= growth[j]
        value += end[j] / assets
        if (j + 1) % 12 == 0 or j + 1 == len(start):
            best = max(best, value)
    return best


def _sixteen(reserves: dict[int, float]) -> float:
    if reserves.keys() != set(range(1, 17)):
        raise ValueError("Expected scenarios 1 through 16")
    return max(reserves.values())


def exclusion_ratio(
    lower: dict[int, float],
    own: dict[int, float],
    higher: dict[int, float],
    benefits_on_9: float,
) -> float | None:
    """Pass the three runs in order of increasing mortality improvement."""
    largest = max(_sixteen(lower), _sixteen(own), _sixteen(higher))
    if benefits_on_9 <= 0:
        return None
    return (largest - own[9]) / benefits_on_9


def single_scenario_ratio(reserves: dict[int, float], benefits_on_12: float) -> float | None:
    largest = _sixteen(reserves)
    if benefits_on_12 <= 0:
        return None
    return (largest - reserves[12]) / benefits_on_12


def stochastic_reserve(reserves: dict[int, float]) -> tuple[float, int]:
    """Return the worst 30% average and the scenario used to share it."""
    reserve = worst_average(list(reserves.values()))
    # A fractional scenario weight can round a constant tail just below its common value.
    highest = max(reserves.values())
    if 10 * sum(value == highest for value in reserves.values()) >= 3 * len(reserves):
        reserve = highest
    eligible = [s for s, value in reserves.items() if value <= reserve]
    scenario = min(eligible, key=lambda s: (-reserves[s], s))
    return reserve, scenario


def allocate(
    group_reserve: float, apv: list[float], surrender_values: list[float | None]
) -> list[float]:
    """Use None for income contracts and a number (including zero) for fixed contracts."""
    minimum = [
        max(value, 0.0) if surrender is None else surrender
        for value, surrender in zip(apv, surrender_values, strict=True)
    ]
    excess = group_reserve - math.fsum(minimum)
    if excess == 0:
        return minimum
    if excess < 0:
        weights = [
            m if sv is None else 0.0 for m, sv in zip(minimum, surrender_values, strict=True)
        ]
    else:
        weights = [max(value - m, 0.0) for value, m in zip(apv, minimum, strict=True)]
        if not any(weights):
            weights = minimum
    total = math.fsum(weights)
    if total == 0:
        raise ValueError("No contract has weight for the remaining reserve")
    return [m + excess * w / total for m, w in zip(minimum, weights, strict=True)]
