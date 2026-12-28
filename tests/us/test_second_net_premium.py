"""Checks using invented mortality only."""

import math
from dataclasses import replace

from tests.us.second_calculation import (
    Policy,
    level_term,
    nonforfeiture_rate,
    statutory_rate,
    term_rate,
    whole_life,
)


def gompertz(age: int) -> float:
    return 0.001 * 1.09 ** (age - 40)


def no_renewal(age: int) -> float:
    raise AssertionError(f"Unexpected renewal at age {age}")


def close(actual: float, expected: float) -> None:
    assert math.isclose(actual, expected, rel_tol=1e-11, abs_tol=1e-8), (actual, expected)


TERM = Policy(
    product="term",
    issue_age=40,
    sum_assured=100_000.0,
    annual_premium=200.0,
    instalments_per_year=4,
    completed_months=14,
    level_period=10,
    expiry_age=51,
    policy_fee=20.0,
)
LIFE = Policy(
    product="whole_life",
    issue_age=40,
    sum_assured=100_000.0,
    annual_premium=3000.0,
    instalments_per_year=2,
    completed_months=127,
    premium_years=10,
)


def test_2026_example_and_rounding_ties() -> None:
    # The page supplies s for 2026. These averages are synthetic.
    assert statutory_rate(0.05, 0.045, 21) == 0.035
    assert term_rate(0.035) == 0.045  # 4.375% ties up
    assert nonforfeiture_rate(0.035, 0.02) == 0.045
    assert statutory_rate(0.0425, 0.05, 10) == 0.035  # 3.625% ties down
    assert statutory_rate(0.04250000000001, 0.05, 10) == 0.0375
    assert term_rate(0.03499999999999) == 0.0425


def test_rate_bands_previous_year_and_bounds() -> None:
    assert statutory_rate(0.08, 0.07, 10) == 0.05
    assert statutory_rate(0.07, 0.08, 11) == 0.0475
    assert statutory_rate(0.07, 0.08, 20) == 0.0475
    assert statutory_rate(0.07, 0.08, 21) == 0.045
    assert statutory_rate(0.11, 0.12, 10) == 0.065
    assert statutory_rate(0.07, 0.08, 10, previous=0.0475) == 0.0475
    assert statutory_rate(0.07, 0.08, 10, previous=0.045) == 0.05
    assert term_rate(0.08) == 0.095
    assert nonforfeiture_rate(0.035, 0.046) == 0.046


def test_term_renewal_limit_and_premium_jump() -> None:
    # A single renewal makes the capped net premium exactly 135% of q b.
    v = 1 / 1.045
    b = TERM.sum_assured * (1 - v) / math.log(1.045)
    benefits = adjusted = 0.0
    weight = 1.0
    for year in range(1, 11):
        mortality = gompertz(39 + year)
        benefits += weight * mortality * b
        if year > 1:
            adjusted += weight * (180.0 if year <= 5 else 200.0)
        weight *= v * (1 - mortality)
        if year < 10:
            weight *= 0.94

    def at_five_times(age: int) -> float:
        assert age == 50
        return 9.8  # 980 plus the fee of 20

    capped = level_term(TERM, gompertz, at_five_times, 0.045)
    renewal_benefit = gompertz(50) * b
    close(capped.net_premium[10], 1.35 * renewal_benefit)
    close(capped.ratio_renewal, 1.35 * renewal_benefit / 1000)
    assert capped.ratio_level > capped.ratio_renewal
    close(capped.ratio_level, (benefits + 250 - 0.35 * weight * 0.20 * renewal_benefit) / adjusted)
    close(capped.terminal[0], -0.0025 * TERM.sum_assured)

    uncapped = level_term(TERM, gompertz, lambda age: 2.3, 0.045)
    expected = (benefits + 250 + weight * 0.30 * renewal_benefit) / (adjusted + weight * 0.30 * 250)
    close(uncapped.ratio_level, expected)
    close(uncapped.ratio_renewal, expected)
    close(uncapped.net_premium[10], 250 * expected)
    assert uncapped.net_premium[10] < 1.35 * renewal_benefit
    close(uncapped.terminal[0], -250)


def test_term_without_renewal_and_monthly_interpolation() -> None:
    policy = replace(TERM, expiry_age=50)
    result = level_term(policy, gompertz, no_renewal, 0.045)
    assert len(result.terminal) == 11
    assert result.terminal[-1] == 0
    assert result.net_premium[0] == 0
    assert result.ratio_level == result.ratio_renewal
    assert result.cash_values == ()
    assert result.cash_value == result.nonforfeiture_premium == 0
    close(result.terminal[0], -250)
    close(result.net_premium[1], 180 * result.ratio_level)
    close(result.net_premium[5], 200 * result.ratio_level)
    start = result.terminal[1] + result.net_premium[1]
    close(result.reserve_before_floors, (10 * start + 2 * result.terminal[2]) / 12)
    close(result.deferred_premium, 0.75 * result.net_premium[1])
    close(result.cost_of_insurance_floor, gompertz(41) * policy.sum_assured / 12)
    close(result.npr, max(result.reserve_before_floors, result.cost_of_insurance_floor))


def test_term_first_year_floor_and_anniversary() -> None:
    policy = replace(TERM, completed_months=1, expiry_age=50, instalments_per_year=1)
    first = level_term(policy, gompertz, no_renewal, 0.045)
    assert first.deferred_premium == 0
    assert first.reserve_before_floors < 0
    close(first.npr, gompertz(40) * policy.sum_assured * 11 / 12)
    anniversary = level_term(replace(policy, completed_months=12), gompertz, no_renewal, 0.045)
    assert anniversary.reserve_before_floors == first.terminal[1]
    assert anniversary.cost_of_insurance_floor == anniversary.deferred_premium == 0


def test_term_renewals_by_age_until_mortality_reaches_one() -> None:
    # The rating makes death certain at 58, partway through the renewal years.
    policy = replace(TERM, expiry_age=60, rating=220.0, completed_months=18 * 12 + 1)

    def renewal(age: int) -> float:
        return float(age - 40)

    result = level_term(policy, gompertz, renewal, 0.045)
    for age in range(50, 60):
        gross = (age - 40) * 100 + 20
        close(result.net_premium[age - 40], gross * result.ratio_renewal)
    b = policy.sum_assured * (1 - 1 / 1.045) / math.log(1.045)
    assert policy.rating * gompertz(57) < 1 < policy.rating * gompertz(58)
    close(result.cost_of_insurance_floor, policy.sum_assured * 2 / 12)
    close(result.terminal[18], b - result.net_premium[18])
    mortality = policy.rating * gompertz(57)
    continuation = (1 - mortality) * 0.90 * result.terminal[18] / 1.045
    close(result.terminal[17], mortality * b - result.net_premium[17] + continuation)
    assert result.terminal[19:] == (0.0, 0.0)


def test_life_expense_and_paid_up_years() -> None:
    # At zero interest benefits are exactly SA. For ten payments P19 binds.
    result = whole_life(LIFE, gompertz, 0.0, 0.045)
    survival = 1.0
    annuity19 = 0.0
    for age in range(41, 60):
        annuity19 += survival
        survival *= 1 - gompertz(age)
    expense = LIFE.sum_assured * (1 / annuity19 - gompertz(40))
    close(result.terminal[0], -expense)
    assert result.ratio_renewal == 0
    close(result.ratio_level, result.net_premium[0] / LIFE.annual_premium)
    assert result.net_premium[:10] == (result.net_premium[0],) * 10
    assert result.net_premium[10:] == (0.0,) * 71
    close(result.terminal[10], LIFE.sum_assured)
    close(result.reserve_before_floors, LIFE.sum_assured)
    assert result.deferred_premium == 0
    assert result.cash_values[0] == 0
    assert result.cash_values[-1] == result.terminal[-1] == LIFE.sum_assured
    close(result.cash_value, (5 * result.cash_values[10] + 7 * result.cash_values[11]) / 12)


def test_life_long_premium_term() -> None:
    # With more than 19 later payments, (B - c) / a' is smaller than P19.
    policy = replace(LIFE, premium_years=81, completed_months=12)
    result = whole_life(policy, gompertz, 0.035, 0.045)
    b = policy.sum_assured * (1 - 1 / 1.035) / math.log(1.035)
    weight = 1.0
    later = later_benefits = 0.0
    for age in range(40, 121):
        if age > 40:
            later += weight
            later_benefits += weight * gompertz(age) * b
        weight *= (1 - gompertz(age)) / 1.035
    later_benefits += weight * policy.sum_assured
    expense = later_benefits / later - gompertz(40) * b
    close(result.terminal[0], -expense)
    close(result.reserve_before_floors, result.terminal[1])


def test_single_payment_cash_value_and_maturity() -> None:
    policy = replace(LIFE, issue_age=119, premium_years=1, completed_months=18)
    result = whole_life(policy, gompertz, 0.05, 0.01)
    sa = policy.sum_assured
    close(result.terminal[0], 0)
    assert result.net_premium[1] == 0
    # The last year pays SA at year end under either nonforfeiture outcome.
    u = 1 / 1.01
    benefits = sa * (gompertz(119) * u + (1 - gompertz(119)) * u**2)
    close(result.nonforfeiture_premium, benefits + 0.06 * sa)
    close(result.cash_values[1], u * sa)
    close(result.cash_value, (1 + u) * sa / 2)
    assert result.npr == result.cash_value > result.reserve_before_floors
    maturity = whole_life(replace(policy, completed_months=24), gompertz, 0.05, 0.01)
    assert maturity.npr == maturity.cash_value == maturity.reserve_before_floors == sa


def test_capped_mortality_and_zero_survival() -> None:
    policy = replace(LIFE, rating=3.0)
    result = whole_life(policy, gompertz, 0.035, 0.045)
    age = policy.issue_age
    while policy.rating * gompertz(age) < 1:
        age += 1
    t = age - policy.issue_age
    b = policy.sum_assured * (1 - 1 / 1.035) / math.log(1.035)
    close(result.terminal[t], b)
    assert result.terminal[t + 1 : -1] == (0.0,) * (120 - age)
    assert result.terminal[-1] == policy.sum_assured
