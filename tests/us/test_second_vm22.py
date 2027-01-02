"""Hand checks for the independent VM-22 calculation."""

import math
from dataclasses import replace
from datetime import date

import pytest

from tests.us.second_annuity import Assumptions, FixedAnnuity, IncomeAnnuity
from tests.us.second_vm22 import (
    FIXED,
    INCOME,
    Contract,
    Settings,
    allocate,
    calculate,
    formula_reason,
    scenario_reserve,
    value_scenario,
)

DATE = date(2029, 1, 1)
FIXED_POLICY = FixedAnnuity(2029, 1, 60, 0, 100.0, 0.0, 0.0, 1, 1)
FIXED_CONTRACT = Contract("fixed", FIXED_POLICY, Assumptions(), DATE)
INCOME_CONTRACT = Contract(
    "income",
    IncomeAnnuity(2029, 1, 70, 0, 17.0, 2, False, False),
    Assumptions(us_income_annuity_valuation_rates=lambda year, quarter, letter: 0.0),
    DATE,
)


def test_issue_year_and_block_move() -> None:
    settings = Settings(date(2030, 12, 31), principle_based_from=date(2028, 5, 1))
    assert formula_reason(date(2025, 12, 31), settings) == "year of issue"
    # A contract that never moved keeps the valuation law, also when it is valued after 2029.
    assert formula_reason(date(2028, 4, 30), settings) == "Principle_Based_From"
    assert formula_reason(date(2028, 5, 1), settings) is None
    assert formula_reason(date(2029, 1, 1), Settings(DATE)) is None
    with pytest.raises(ValueError, match="Principle_Based_From"):
        formula_reason(date(2028, 12, 31), Settings(DATE))


def test_zero_interest_one_contract() -> None:
    # Twelve expenses of 1 and maturity of 100. IMR of 2 reduces 112 to 110.
    contract = replace(FIXED_CONTRACT, basis=Assumptions(maintenance_expense=12.0))
    settings = Settings(DATE, interest_maintenance_reserve={FIXED: 2.0})
    result = calculate([contract], settings, {1: [0.0] * 12})
    group = result.groups[0]
    assert group.chosen is not None
    assert group.chosen.scenario_reserves == {1: 110.0}
    assert group.chosen.reserve == 110.0
    assert result.policies["fixed"].minimum_reserve == 110.0
    assert result.policies["fixed"].rule == "STOCHASTIC_RESERVE"


def test_bisection_uses_monthly_timing_and_year_ends() -> None:
    # First month requires 10 + 20/2. The receipt in month two reduces this
    # by 10/2 before the first checkpoint. The last month reduces it again.
    start = [10.0] + [0.0] * 12
    end = [20.0, -10.0] + [0.0] * 10 + [-20.0]
    growth = [2.0] + [1.0] * 12
    assert scenario_reserve(start, end, growth, 0.0) == 15.0
    assert scenario_reserve([1.0], [4.0], [2.0], 0.0) == 3.0
    assert scenario_reserve([0.0], [-1.0], [1.0], 0.0, -2.0) == 2.0


def test_aggregate_surrender_floor_and_negative_excess() -> None:
    # The combined outgo is 134. Combined IMR is 40, so surrender of 100 wins.
    # The income contract bears all 34 of the excess reduction.
    settings = Settings(DATE, aggregate=True, interest_maintenance_reserve={FIXED: 10, INCOME: 30})
    scenarios = {1: [0.0] * 12}
    contracts = [FIXED_CONTRACT, INCOME_CONTRACT]
    result = calculate(contracts, settings, scenarios)
    assert len(result.groups) == 1
    assert set(result.groups[0].products) == {FIXED, INCOME}
    assert result.minimum_reserve == 100.0
    assert result.policies["fixed"].minimum_reserve == 100.0
    assert result.policies["income"].minimum_reserve == 0.0
    separate = calculate(contracts, replace(settings, aggregate=False), scenarios)
    assert separate.minimum_reserve == 104.0
    assert allocate(25.0, [15.0, 10.0, 20.0], [10.0, None, None]) == [10.0, 5.0, 10.0]


def test_allocate_with_zero_apv_less_mav() -> None:
    assert allocate(45.0, [10.0, 20.0], [10.0, None]) == [15.0, 30.0]
    assert allocate(10.0, [0.0, 0.0], [None, 0.0]) == [5.0, 5.0]


def test_both_spreads_and_fractional_tail() -> None:
    # Only month two earns the new investment yield. One part in twelve rolls.
    # On the base mix, S is 34 on scenario 1 and 17 + 17/2 on scenarios 2 to 5.
    # The base tail takes all of 34 and half of 25.5.
    coupon = 2 * (math.sqrt(1 + 12 * (2**12 - 1)) - 1)
    scenarios = {1: [0.0, 0.0]} | dict.fromkeys(range(2, 6), [0.0, coupon])
    result = calculate([INCOME_CONTRACT], Settings(DATE, alternative_spread=-0.6), scenarios)
    group = result.groups[0]
    assert group.base is not None and group.alternative is not None
    assert group.base.reserve == pytest.approx((34 + 25.5 / 2) / 1.5)
    assert group.base.allocation_scenario == 2
    assert group.alternative.scenario_reserves[1] == pytest.approx(17 + 17 / 0.95 ** (1 / 12))
    assert group.chosen == group.alternative
    assert result.minimum_reserve == group.alternative.reserve
    tie = calculate([INCOME_CONTRACT], Settings(DATE, alternative_spread=0.0), scenarios)
    assert tie.groups[0].chosen is tie.groups[0].base


def test_alternative_spread_changes_assets_only() -> None:
    p = replace(FIXED_POLICY, completed_months=12, contract_years=2, minimum_rate=-0.7)
    contract = replace(FIXED_CONTRACT, policy=p)
    value = value_scenario([contract], Settings(DATE), [0.0] * 12, -0.6)
    # Main spread is zero, so maturity pays 100. At month t the alternative
    # portfolio earns -0.6 * (t-1)/12 with t-1 of its original parts replaced.
    growth = math.prod((1 - 0.6 * t / 12) ** (1 / 12) for t in range(12))
    assert value.apv["fixed"] == pytest.approx(100 / growth)


def test_exclusion_and_single_scenario_strict_limit() -> None:
    # Two guaranteed payments of 17. The special paths earn 17/16 in month two,
    # giving 33 on scenarios 9 and 12. The other paths give 34. Ratio = 1/33.
    coupon = 2 * (math.sqrt(1 + 12 * ((17 / 16) ** 12 - 1)) - 1)
    scenarios = dict.fromkeys(range(1, 17), [0.0, 0.0]) | {9: [0.0, coupon], 12: [0.0, coupon]}
    settings = Settings(
        DATE,
        exclusion_test=True,
        exclusion_limit=0.04,
        improvement_change=0.01,
        single_scenario_products=(INCOME,),
    )
    result = calculate([INCOME_CONTRACT], settings, test_scenarios=scenarios)
    row = result.products[INCOME]
    exclusion = row.exclusion
    assert exclusion is not None
    assert exclusion.baseline_benefits == 33.0
    assert exclusion.ratio == 1 / 33
    assert exclusion.passes
    assert len(exclusion.values) == 48
    assert exclusion.values[-0.01, 1] == 34.0
    assert exclusion.values[0.01, 9] == 33.0
    assert exclusion.largest == (0.0, 1)
    assert exclusion.largest_improvements == {"income": 0.0}
    assert row.formula_reserve == 34.0
    assert row.formula_counts == {"exclusion test": 1}
    assert row.single_scenario is None

    boundary = replace(settings, exclusion_limit=1 / 33)
    result = calculate([INCOME_CONTRACT], boundary, test_scenarios=scenarios)
    row = result.products[INCOME]
    assert row.exclusion is not None and not row.exclusion.passes
    assert row.single_scenario is not None
    assert row.single_scenario.ratio == boundary.exclusion_limit
    assert not row.single_scenario.passes
    assert result.policies["income"].rule == "STOCHASTIC_RESERVE"
    assert result.minimum_reserve is None

    deterministic = replace(settings, exclusion_test=False, aggregate=True, alternative_spread=-0.6)
    result = calculate([FIXED_CONTRACT, INCOME_CONTRACT], deterministic, {1: [0.0] * 12}, scenarios)
    group = result.groups[0]
    assert group.products == (INCOME,)
    assert group.base is not None and group.base.reserve == 33.0
    assert group.alternative is not None and group.chosen == group.alternative
    assert group.alternative.allocation_scenario == 12
    assert result.policies["income"].rule == "DETERMINISTIC_RESERVE"
    assert result.groups[1].products == (FIXED,)


def test_exclusion_reprojects_each_improvement() -> None:
    basis = replace(
        INCOME_CONTRACT.basis,
        annuity_terminal_age=72,
        own_mortality=lambda age: 0.75 if age == 71 else 0.0,
    )
    p = IncomeAnnuity(2029, 1, 70, 0, 1.0, 0, False, True)
    contract = Contract("income", p, basis, DATE)
    settings = Settings(DATE, exclusion_test=True, exclusion_limit=0.06, improvement_change=0.01)
    scenarios = dict.fromkeys(range(1, 17), [0.0] * 24)
    result = calculate([contract], settings, test_scenarios=scenarios)
    test = result.products[INCOME].exclusion
    assert test is not None
    # Year one pays 12. Year two pays the geometric series of monthly survivals.
    for shift in (-0.01, 0.0, 0.01):
        stay = (1 - 0.75 * (1 - shift)) ** (1 / 12)
        assert test.values[shift, 1] == pytest.approx(12 + stay * (1 - stay**12) / (1 - stay))
    assert test.largest == (0.01, 1)
    assert test.largest_improvements == {"income": 0.01}


def test_no_benefits_and_missing_exclusion_valuation_rate() -> None:
    policy = replace(INCOME_CONTRACT.policy, guarantee_months=0)
    contract = replace(INCOME_CONTRACT, policy=policy)
    settings = Settings(DATE, exclusion_test=True, exclusion_limit=0.06, improvement_change=0.01)
    scenarios = dict.fromkeys(range(1, 17), [])
    result = calculate([contract], settings, test_scenarios=scenarios)
    test = result.products[INCOME].exclusion
    assert test is not None
    assert test.ratio is None and not test.passes
    with pytest.raises(ValueError, match="Missing valuation rate"):
        calculate([replace(contract, basis=Assumptions())], settings, test_scenarios=scenarios)
