"""Independent VM-22 calculation from docs/united-states.md, with amounts in memory."""

import math
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

from tests.us.second_annuity import (
    Assumptions,
    FixedAnnuity,
    IncomeAnnuity,
    formula_reserve_fixed,
    formula_reserve_income,
    project_fixed,
    project_income,
)
from tests.us.second_vm20 import earned_rates, worst_average

FIXED = "US_FIXED_ANNUITY"
INCOME = "US_INCOME_ANNUITY"
type Product = Literal["US_FIXED_ANNUITY", "US_INCOME_ANNUITY"]
type Rule = Literal["FORMULA_RESERVE", "STOCHASTIC_RESERVE", "DETERMINISTIC_RESERVE"]
type ModelRule = Literal["STOCHASTIC_RESERVE", "DETERMINISTIC_RESERVE"]
type FormulaReason = Literal["year of issue", "Principle_Based_From", "exclusion test"]
type Scenarios = dict[int, list[float]]  # N-year coupon yields, indexed from TIME 0.

TRANSITION = date(2026, 1, 1)
MANDATORY = date(2029, 1, 1)


@dataclass(frozen=True)
class Contract:
    identifier: str
    policy: FixedAnnuity | IncomeAnnuity
    basis: Assumptions
    issued: date

    @property
    def product(self) -> Product:
        return FIXED if isinstance(self.policy, FixedAnnuity) else INCOME

    @property
    def surrender_value(self) -> float | None:
        p = self.policy
        if isinstance(p, IncomeAnnuity):
            return None
        if p.completed_months >= 12 * p.contract_years:
            return 0.0
        charge = 0.0
        if p.completed_months < 12 * p.guarantee_years:
            charge = self.basis.surrender_charge(max(1, (p.completed_months + 11) // 12))
        return p.account_value * (1 - charge)

    @property
    def months(self) -> int:
        p = self.policy
        if isinstance(p, FixedAnnuity):
            last = 12 * p.contract_years
        else:
            terminal = 12 * (self.basis.annuity_terminal_age - p.issue_age)
            last = max(p.guarantee_months, terminal if p.alive else 0)
        return max(0, last - p.completed_months)


@dataclass(frozen=True)
class Settings:
    valuation_date: date
    starting_yield: float = 0.0
    asset_years: int = 1
    spread: float = 0.0
    alternative_spread: float | None = None
    interest_maintenance_reserve: dict[Product, float] | None = None
    principle_based_from: date | None = None
    exclusion_test: bool = False
    exclusion_limit: float | None = None
    improvement_change: float | None = None
    single_scenario_products: tuple[Product, ...] = ()
    aggregate: bool = False


@dataclass(frozen=True)
class ScenarioValue:
    reserve: float
    benefits: float
    apv: dict[str, float]


@dataclass(frozen=True)
class RatioTest:
    ratio: float | None
    limit: float
    passes: bool
    baseline: int
    baseline_benefits: float
    values: dict[tuple[float, int], float]  # (shift in improvement, scenario number)
    largest: tuple[float, int]
    largest_improvements: dict[str, float]


@dataclass(frozen=True)
class Mix:
    spread: float
    scenario_reserves: dict[int, float]
    reserve: float
    allocation_scenario: int


@dataclass(frozen=True)
class Group:
    products: tuple[Product, ...]
    rule: ModelRule
    base: Mix | None
    alternative: Mix | None

    @property
    def chosen(self) -> Mix | None:
        if self.base and self.alternative and self.alternative.reserve > self.base.reserve:
            return self.alternative
        return self.base

    @property
    def minimum_reserve(self) -> float | None:
        return None if self.chosen is None else self.chosen.reserve


@dataclass(frozen=True)
class PolicyReserve:
    rule: Rule
    minimum_reserve: float | None
    formula_reason: FormulaReason | None = None


@dataclass(frozen=True)
class ProductResult:
    formula_reserve: float | None
    formula_counts: dict[FormulaReason, int]
    exclusion: RatioTest | None
    single_scenario: RatioTest | None
    minimum_reserve: float | None


@dataclass(frozen=True)
class Results:
    products: dict[Product, ProductResult]
    groups: list[Group]
    policies: dict[str, PolicyReserve]
    minimum_reserve: float | None
    not_covered: None = None


def formula_reason(issued: date, settings: Settings) -> FormulaReason | None:
    """Return the reason for using the valuation law, or None for a VM-22 candidate."""
    if settings.valuation_date < TRANSITION:
        raise ValueError("The valuation date must be in 2026 or later")
    if settings.principle_based_from is not None:
        if not TRANSITION <= settings.principle_based_from <= MANDATORY:
            raise ValueError("Principle_Based_From must be between 2026-01-01 and 2029-01-01")
    if issued < TRANSITION:
        return "year of issue"
    if issued >= MANDATORY:
        return None
    if settings.principle_based_from is None:
        raise ValueError("Principle_Based_From is required for issues in 2026 through 2028")
    return "Principle_Based_From" if issued < settings.principle_based_from else None


def scenario_reserve(
    start: list[float],
    end: list[float],
    growth: list[float],
    surrender_value: float,
    interest_maintenance_reserve: float = 0.0,
) -> float:
    """Find the least starting assets that pay outgo and are solvent at every year end."""
    if len(start) != len(end) or len(growth) < len(start):
        raise ValueError("The outgo and growth must cover the projection")
    if any(not 0 < factor < math.inf for factor in growth):
        raise ValueError("Portfolio growth factors must be positive and finite")

    def solvent(assets: float) -> bool:
        for t, (before, after) in enumerate(zip(start, end, strict=True), 1):
            assets = (assets - before) * growth[t - 1] - after
            # Positive growth with zero further outgo preserves the final month's sign.
            if (t % 12 == 0 or t == len(start)) and assets < 0:
                return False
        return True

    high = 0.0
    if not solvent(high):
        low = 0.0
        high = max(1.0, math.fsum(map(abs, start)) + math.fsum(map(abs, end)))
        while not solvent(high):
            high *= 2
            if not math.isfinite(high):
                raise ValueError("Could not bracket the starting assets")
        while True:
            middle = low + (high - low) / 2
            if middle == low or middle == high:
                break
            if solvent(middle):
                high = middle
            else:
                low = middle
    # At a checkpoint, assets are X(t) times the initial amount less discounted
    # outgo to date. Since X(t) is positive, the solvency boundary is max P(n).
    return max(surrender_value, high - interest_maintenance_reserve)


def value_scenario(
    contracts: list[Contract],
    settings: Settings,
    coupon_n: list[float],
    spread: float,
    improvement_shift: float = 0.0,
) -> ScenarioValue:
    """Value a single contract or group, using each product's IMR once."""
    months = max((contract.months for contract in contracts), default=0)
    if len(coupon_n) < months:
        raise ValueError("The scenario ends before the last contract")
    earned = earned_rates(coupon_n, settings.starting_yield, settings.asset_years, spread, months)
    roi = []
    growth = []
    discounts = [1.0]
    for t, rate in enumerate(earned):
        new_factor = (1 + coupon_n[t] / 2) ** 2 + settings.spread
        if not 0 < 1 + rate < math.inf or not 0 < new_factor < math.inf:
            raise ValueError("Scenario rates must produce positive finite growth")
        roi.append(new_factor ** (1 / 12) - 1)
        growth.append((1 + rate) ** (1 / 12))
        discounts.append(discounts[-1] / growth[-1])

    start = [0.0] * months
    end = [0.0] * months
    benefits = []
    apv = {}
    for contract in contracts:
        p = contract.policy
        own = contract.basis
        basis = replace(
            own,
            roi=roi,
            future_mortality_improvement=own.future_mortality_improvement + improvement_shift,
        )
        outgo = []
        if isinstance(p, FixedAnnuity):
            projected = project_fixed(p, basis, contract.months)
        else:
            projected = project_income(p, basis, contract.months)
        for t, (before, after) in enumerate(zip(projected.start, projected.end, strict=True)):
            start[t] += before
            end[t] += after
            outgo.append(before * discounts[t] + after * discounts[t + 1])
            if isinstance(p, FixedAnnuity):
                benefits.append(after * discounts[t + 1])
            else:
                payment_discount = discounts[t if p.in_advance else t + 1]
                benefits.append(projected.income_payments[t] * payment_discount)
        apv[contract.identifier] = math.fsum(outgo)

    surrender = math.fsum(contract.surrender_value or 0.0 for contract in contracts)
    imr = settings.interest_maintenance_reserve or {}
    group_imr = math.fsum(imr.get(product, 0.0) for product in {c.product for c in contracts})
    reserve = scenario_reserve(start, end, growth, surrender, group_imr)
    return ScenarioValue(reserve, math.fsum(benefits), apv)


def ratio_test(
    contracts: list[Contract], settings: Settings, scenarios: Scenarios, *, exclusion: bool
) -> RatioTest:
    if scenarios.keys() != set(range(1, 17)):
        raise ValueError("The tests need scenarios 1 through 16")
    limit = settings.exclusion_limit
    if limit is None or not 0 <= limit <= 0.06:
        raise ValueError("Exclusion_Limit must be supplied and be between 0 and 0.06")
    shifts = (0.0,)
    baseline = 12
    if exclusion:
        change = settings.improvement_change
        if change is None or not 0.01 <= change < math.inf:
            raise ValueError("Improvement_Change must be supplied and be at least 0.01")
        shifts = (0.0, -change, change)
        baseline = 9

    values = {}
    baseline_benefits = 0.0
    for shift in shifts:
        for number in sorted(scenarios):
            value = value_scenario(contracts, settings, scenarios[number], settings.spread, shift)
            values[shift, number] = value.reserve
            if (shift, number) == (0.0, baseline):
                baseline_benefits = value.benefits
    largest = max(values, key=values.__getitem__)
    numerator = values[largest] - values[0.0, baseline]
    ratio = numerator / baseline_benefits if baseline_benefits > 0 else None
    improvements = {
        c.identifier: c.basis.future_mortality_improvement + largest[0] for c in contracts
    }
    return RatioTest(
        ratio,
        limit,
        ratio is not None and ratio < limit,
        baseline,
        baseline_benefits,
        values,
        largest,
        improvements,
    )


def allocate(
    reserve: float, apvs: list[float], surrender_values: list[float | None]
) -> list[float]:
    mavs = [
        max(apv, 0.0) if surrender is None else surrender
        for apv, surrender in zip(apvs, surrender_values, strict=True)
    ]
    excess = reserve - math.fsum(mavs)
    if excess == 0:
        return mavs
    if excess < 0:
        weights = [
            mav if sv is None else 0.0 for mav, sv in zip(mavs, surrender_values, strict=True)
        ]
        if not any(weights):
            raise ValueError("A shortfall needs positive income-annuity MAV")
    else:
        weights = [max(apv - mav, 0.0) for apv, mav in zip(apvs, mavs, strict=True)]
        if not any(weights):
            weights = mavs if any(mavs) else [1.0] * len(mavs)
    total = math.fsum(weights)
    return [mav + excess * weight / total for mav, weight in zip(mavs, weights, strict=True)]


def _formula(contract: Contract) -> float:
    p, a = contract.policy, contract.basis
    if isinstance(p, FixedAnnuity):
        return formula_reserve_fixed(p, a)
    return formula_reserve_income(p, a)


def _exclusion_formula(contract: Contract) -> float:
    a = contract.basis
    defaults = Assumptions()
    if contract.product == FIXED:
        missing = a.us_fixed_annuity_valuation_rates is defaults.us_fixed_annuity_valuation_rates
    else:
        missing = a.us_income_annuity_valuation_rates is defaults.us_income_annuity_valuation_rates
    if not missing:
        try:
            return _formula(contract)
        except (KeyError, TypeError) as error:
            raise ValueError(f"Missing valuation rate for {contract.identifier}") from error
    raise ValueError(f"Missing valuation rate for {contract.identifier}")


def _mix(
    contracts: list[Contract],
    settings: Settings,
    scenarios: Scenarios,
    spread: float,
    rule: ModelRule,
) -> Mix:
    reserves = {
        number: value_scenario(contracts, settings, coupons, spread).reserve
        for number, coupons in scenarios.items()
    }
    if rule == "DETERMINISTIC_RESERVE":
        return Mix(spread, reserves, reserves[12], 12)
    reserve = worst_average(list(reserves.values()))
    top = max(reserves.values())
    if 10 * sum(value == top for value in reserves.values()) >= 3 * len(reserves):
        reserve = top  # The exact average of a constant tail is its common value.
    scenario = min(
        (number for number in reserves if reserves[number] <= reserve),
        key=lambda number: (-reserves[number], number),
    )
    return Mix(spread, reserves, reserve, scenario)


def _total(values: list[float | None]) -> float | None:
    if any(value is None for value in values):
        return None
    return math.fsum(value for value in values if value is not None)


def calculate(
    contracts: list[Contract],
    settings: Settings,
    stochastic: Scenarios | None = None,
    test_scenarios: Scenarios | None = None,
) -> Results:
    """Calculate all result amounts from contracts, assumptions and supplied coupon paths."""
    if settings.valuation_date < TRANSITION:
        raise ValueError("The valuation date must be in 2026 or later")
    if any(product != INCOME for product in settings.single_scenario_products):
        raise ValueError("Only income annuities can use the single-scenario test")
    if (settings.exclusion_test or settings.single_scenario_products) and test_scenarios is None:
        raise ValueError("Supply the exclusion scenarios for the requested tests")
    if len({c.identifier for c in contracts}) != len(contracts):
        raise ValueError("Contract identifiers must be unique")

    policies: dict[str, PolicyReserve] = {}
    by_product: dict[Product, list[Contract]] = {}
    candidates: dict[Product, list[Contract]] = {}
    for contract in contracts:
        product = contract.product
        by_product.setdefault(product, []).append(contract)
        reason = formula_reason(contract.issued, settings)
        if reason is None:
            candidates.setdefault(product, []).append(contract)
        else:
            policies[contract.identifier] = PolicyReserve(
                "FORMULA_RESERVE", _formula(contract), reason
            )

    exclusions = {}
    single_scenarios = {}
    groups = []
    needs_stochastic: list[list[Contract]] = []

    def model_group(items: list[Contract], rule: ModelRule, paths: Scenarios | None) -> None:
        base = alternative = None
        if paths is not None:
            base = _mix(items, settings, paths, settings.spread, rule)
            if settings.alternative_spread is not None:
                alternative = _mix(items, settings, paths, settings.alternative_spread, rule)
        group = Group(tuple(sorted({item.product for item in items})), rule, base, alternative)
        groups.append(group)
        chosen = group.chosen
        if chosen is None or paths is None:
            amounts: list[float | None] = [None] * len(items)
        else:
            coupons = paths[chosen.allocation_scenario]
            value = value_scenario(items, settings, coupons, chosen.spread)
            amounts = list(
                allocate(
                    chosen.reserve,
                    [value.apv[c.identifier] for c in items],
                    [c.surrender_value for c in items],
                )
            )
        for item, amount in zip(items, amounts, strict=True):
            policies[item.identifier] = PolicyReserve(rule, amount)

    for product, items in candidates.items():
        if settings.exclusion_test and test_scenarios is not None:
            formula_amounts = [_exclusion_formula(c) for c in items]
            test = ratio_test(items, settings, test_scenarios, exclusion=True)
            exclusions[product] = test
            if test.passes:
                for item, amount in zip(items, formula_amounts, strict=True):
                    policies[item.identifier] = PolicyReserve(
                        "FORMULA_RESERVE", amount, "exclusion test"
                    )
                continue
        if product in settings.single_scenario_products and test_scenarios is not None:
            test = ratio_test(items, settings, test_scenarios, exclusion=False)
            single_scenarios[product] = test
            if test.passes:
                model_group(items, "DETERMINISTIC_RESERVE", {12: test_scenarios[12]})
                continue
        needs_stochastic.append(items)

    if settings.aggregate and needs_stochastic:
        needs_stochastic = [[item for items in needs_stochastic for item in items]]
    for items in needs_stochastic:
        model_group(items, "STOCHASTIC_RESERVE", stochastic)

    products = {}
    for product, items in by_product.items():
        reserves = [policies[item.identifier] for item in items]
        counts: dict[FormulaReason, int] = {}
        for result in reserves:
            if result.formula_reason is not None:
                counts[result.formula_reason] = counts.get(result.formula_reason, 0) + 1
        formula = [r.minimum_reserve for r in reserves if r.rule == "FORMULA_RESERVE"]
        products[product] = ProductResult(
            _total(formula) if formula else None,
            counts,
            exclusions.get(product),
            single_scenarios.get(product),
            _total([r.minimum_reserve for r in reserves]),
        )
    return Results(
        products, groups, policies, _total([r.minimum_reserve for r in policies.values()])
    )
