"""Hand checks for the independent ULSG calculation."""

import math
from dataclasses import astuple, replace

import pytest

from tests.us.second_ulsg import (
    Assumptions,
    BookPolicy,
    Parameters,
    Policy,
    ReserveParameters,
    Scenario,
    book_reserve,
    gross_premium_value,
    net_premium_reserve,
    project,
)


def test_minimum_death_benefit() -> None:
    p = Policy(
        "A",
        500,
        40,
        1,
        1,
        1,
        completed_months=11,
        death_benefit_option="Increasing",
        account_value=800,
        guarantee_account=700,
        tax_factor=lambda age: 2 if age == 40 else 1,
    )
    a = Assumptions(
        lambda age: 0.6,
        0,
        0,
        us_mortality=lambda age: 1 - 0.9**12,
        coi_rates=lambda age: 0.12,
        maximum_coi_rates=lambda age: 0.12,
        guarantee_coi_rates=lambda age: 0.12,
    )
    settings = Parameters()
    (month,) = project(p, a, settings, [0])
    # Twice the account leaves the account itself at risk. Charge 1% on each.
    assert month.contract.coi_charge == 8
    assert month.contract.guarantee_coi_charge == 7
    assert month.contract.death_benefit == 1584
    for basis in (month.be, month.reserving):
        assert basis.death_benefits == pytest.approx(158.4)
        assert basis.maturity_benefits == pytest.approx(0.9 * 792)

    # Conditional deaths = 0.05 / (1 - 11 x 0.05) = 1/9.
    # W pays 1584 or 792. U pays 500 + (1584 - 1292) on death only.
    reserve = net_premium_reserve(p, a, settings)
    assert reserve.npr_insurance_floor == 40
    assert reserve.npr_contract_benefits == pytest.approx(880)
    assert reserve.npr_guarantee_benefits == pytest.approx(88)
    assert reserve.npr == pytest.approx(880)


def test_minimum_never_binds() -> None:
    # Even with a full year's charges deposited, 350 + 12 x 10 < 1000/2.
    p = Policy("B", 1000, 40, 1, 1, 1, account_value=350, guarantee_account=300)
    a = Assumptions(
        lambda age: 0.1,
        0,
        0,
        coi_rates=lambda age: 0.12,
        maximum_coi_rates=lambda age: 0.12,
        guarantee_coi_rates=lambda age: 0.12,
    )
    settings = Parameters()
    other = replace(p, tax_factor=lambda age: 2)
    assert project(other, a, settings, [0] * 12) == project(p, a, settings, [0] * 12)
    assert net_premium_reserve(other, a, settings) == net_premium_reserve(p, a, settings)


def test_npr_anniversaries() -> None:
    p = Policy(
        "A",
        1000,
        40,
        3,
        3,
        2,
        completed_months=12,
        account_value=8.0,
        guarantee_account=20.0,
        guarantee_monthly_charge=1.0,
    )
    a = Assumptions(lambda age: 0.01, statutory_rate=0.04, guarantee_valuation_rate=0.05)
    settings = Parameters(maximum_monthly_fee=1.0)

    # Two deposits pay 36 charges. After month 12 the level account has 18-12=6.
    # With no more deposits, full=24. The contract needs 24-18=6 after month 12.
    # Funded=20/24, contract funded=min(8/6,1), gap=(24-20)/(24-6)=2/9.
    gap = 2 / 9
    lapse = 0.01 * gap + 0.005 * (1 - gap)

    # Each year pays 10 * integral_0^1 (1+i)^(-t) dt in deaths per opening life.
    dg = 10 * (1 - 1 / 1.05) / math.log(1.05)
    dc = 10 * (1 - 1 / 1.04) / math.log(1.04)
    pg = 0.99 * 0.99 / 1.05
    pc = 0.99 / 1.04
    ratio = dg * (1 + pg + pg**2) / (18 * (1 + pg))
    ratio2 = dc * (1 + pc + pc**2) / (18 * (1 + pc))

    # One premium remains. The expense multiplier C is zero at T=1.
    # The contract ends with 8+18-24=2, paid to survivors two years out.
    ug = dg * (1 + 0.99 * (1 - lapse) / 1.05)
    wc = dc * (1 + pc) + 2 * pc**2
    eg = ratio * (18 + 2.50) / (1 + pg)
    ec = ratio2 * (18 + 2.50) / (1 + pc)
    with_guarantee = 20 / 24 * ug - eg
    without = wc - ratio2 * 18 - ec
    # The insurance floor is .01*(1000-8)/12. The cash floor is 8.
    result = net_premium_reserve(p, a, settings)
    assert astuple(result) == pytest.approx(
        (
            with_guarantee,
            without,
            18,
            18,
            24,
            6,
            6,
            1,
            20 / 24,
            ratio2,
            gap,
            lapse,
            wc,
            ratio,
            ratio2 * 18,
            ug,
            ec,
            eg,
            0.01 * 992 / 12,
            8,
            with_guarantee,
            8,
        ),
        rel=1e-12,
    )

    # At month 24 one year remains: full=f=paid=12, actual account=6.
    # There are no premiums or allowances left. The funded contract pays .5*dc.
    result = net_premium_reserve(
        replace(p, completed_months=24, guarantee_account=12, account_value=6), a, settings
    )
    assert result.npr_without_guarantee == pytest.approx(dc / 2, rel=1e-12)
    assert result.npr_with_guarantee == pytest.approx(dg, rel=1e-12)
    assert round(result.npr_without_guarantee, 6) == 4.903218
    assert round(result.npr_with_guarantee, 6) == 9.759969


def test_midyear_and_expired_guarantee() -> None:
    p = Policy(
        "A",
        100,
        40,
        2,
        1,
        1,
        completed_months=6,
        account_value=18,
        guarantee_account=6,
        guarantee_monthly_charge=1,
    )
    a = Assumptions(lambda age: 0.12, 0, 0)
    settings = Parameters(maximum_monthly_fee=1)
    midyear = net_premium_reserve(p, a, settings)
    # 6% deaths in the last half of year one per .94 surviving lives at D.
    assert midyear.npr_guarantee_benefits == pytest.approx(6 / 0.94)
    assert midyear.npr_guarantee_allowance == 0
    assert midyear.npr_contract_net_premiums == 0
    assert midyear.npr_contract_benefits == pytest.approx((6 + 0.88 * 12) / 0.94)
    expired = net_premium_reserve(replace(p, completed_months=13), a, settings)
    assert expired.npr_guarantee_benefits == expired.npr_guarantee_full == 0
    assert expired.npr_before_floors == expired.npr_without_guarantee


def test_projection_waives_charges_and_then_uses_grace() -> None:
    p = Policy(
        "A",
        100,
        40,
        2,
        1,
        1,
        completed_months=11,
        grace_months_elapsed=1,
        guarantee_account=0.996,
        guarantee_monthly_charge=1,
    )
    # These yearly rates are 10% and 20% per month before margins.
    a = Assumptions(
        lambda age: 0.01,
        0,
        0,
        us_mortality=lambda age: 1 - 0.9**12,
        guarantee_lapses=lambda year: 1 - 0.8**12,
        renewal_fixed=12,
        claim_expense_share=0.1,
    )
    settings = Parameters(
        monthly_policy_fee=4, prudent_margin_guarantee_lapse=-1, prudent_margin_expense=0.5
    )
    first, second, third, *_ = project(p, a, settings, [0.0] * 13)
    assert first.contract.guarantee_holds
    assert first.contract.closing_guarantee_account == pytest.approx(-0.004)
    assert first.contract.charge_shortfall == 4
    assert first.contract.grace_months == 0
    assert first.be.deaths == pytest.approx(0.1)
    assert first.be.surrenders == pytest.approx(0.18)
    assert first.be.lives_end == pytest.approx(0.72)
    assert first.be.end_outgo == pytest.approx(11)
    assert first.reserving.surrenders == 0
    assert second.contract.grace_months == 1
    assert second.reserving.renewal_expenses == pytest.approx(0.9 * 1.5)
    assert third.contract.grace_months == 2
    assert third.be.depletion_lapses == pytest.approx(0.72 * 0.9**2)
    assert third.be.lives_end == 0


def test_projection_increasing_benefit_and_maturity() -> None:
    p = Policy(
        "A",
        120,
        40,
        1,
        1,
        1,
        completed_months=11,
        account_value=20,
        death_benefit_option="Increasing",
        planned_premium=120,
        minimum_credited_rate=0.03,
    )
    a = Assumptions(
        lambda age: 0.0,
        0,
        0,
        us_mortality=lambda age: 1 - 0.9**12,
        coi_rates=lambda age: 0.1,
        commissions=lambda year: 0.1,
        surrender_rates=lambda year: 1,
        premium_patterns=lambda year: 0.5,
    )
    settings = Parameters(premium_load=0.2, monthly_policy_fee=2)
    (row,) = project(p, a, settings, [0])
    # The instalment is 120/12/2=5. Charges are 1+2+120*.1/12=4.
    # The floor credits 21 at 3% annual. Deaths receive 120 plus the account.
    balance = 21 * 1.03 ** (1 / 12)
    assert row.contract.premium == 5
    assert row.contract.charges_paid == 4
    assert row.contract.floor_credit == pytest.approx(balance - 21)
    assert row.be.death_benefits == pytest.approx(0.1 * (120 + balance))
    assert row.be.surrenders == 0
    assert row.be.maturity_benefits == pytest.approx(0.9 * balance)
    assert row.be.opening_account_in_force + row.be.premiums - row.be.charges_paid_in_force + (
        row.be.interest_in_force
    ) == pytest.approx(row.be.account_released + row.be.closing_account_in_force)
    assert row.be.start_outgo == -0.9 * 5
    assert gross_premium_value([row.be], [0.01]) == pytest.approx(-4.5 + (12 + balance) / 1.01)


def test_book_both_spreads_given_and_solved_assets() -> None:
    p = Policy("A", 100, 40, 1, 1, 0, completed_months=10, account_value=120)
    a = Assumptions(lambda age: 0.0, 0, 0)
    policies = [
        BookPolicy(p, a, Parameters()),
        BookPolicy(replace(p, policy_number="B", account_value=240), a, Parameters()),
    ]
    flat = Scenario([0.0] * 12, [0.0] * 12)
    exclusion = dict.fromkeys(range(1, 17), flat)
    stochastic = {1: flat}
    alternate = 12 * (1.01**12 - 1)
    settings = ReserveParameters(
        0, 1, 0, alternate, starting_assets=300, interest_maintenance_reserve=5, additional_amount=7
    )
    result = book_reserve(policies, exclusion, settings, stochastic)
    assert result.exclusion_scenarios[9].cashflows.start == [0, 0]
    assert result.exclusion_scenarios[9].cashflows.end == [0, 360]
    assert result.exclusion_scenarios[9].cashflows.benefits == [0, 360]
    assert result.exclusion_ratio == 0
    assert result.passes_exclusion
    assert result.deterministic_primary == pytest.approx(355)
    assert result.deterministic_alternative == pytest.approx(360 / 1.01 - 5)
    assert result.stochastic_primary is not None and result.stochastic_alternative is not None
    assert result.stochastic_primary.reserve == pytest.approx(362)
    assert not result.stochastic_primary.inside_range
    # The 57 shortage at month two grows until the end of the projection year.
    growth = math.prod((1 + k * alternate / 12) ** (1 / 12) for k in range(2, 12))
    assert result.stochastic_alternative.reserve == pytest.approx(302 + 57 * growth)
    assert result.minimum_reserve == pytest.approx(max(362, 302 + 57 * growth))
    assert result.policy_shares == pytest.approx(
        {"A": result.minimum_reserve / 3, "B": 2 * result.minimum_reserve / 3}
    )

    solved = book_reserve(policies, exclusion, replace(settings, starting_assets=None), stochastic)
    assert solved.stochastic_primary is not None and solved.stochastic_alternative is not None
    assert solved.stochastic_primary.starting_assets == pytest.approx(360, rel=1e-12)
    assert solved.stochastic_alternative.starting_assets == pytest.approx(360 / 1.01, rel=1e-12)
    assert solved.minimum_reserve == pytest.approx(362)
    assert book_reserve(policies, exclusion, settings).minimum_reserve == pytest.approx(360)
    assert (
        book_reserve(policies, exclusion, replace(settings, hedging_programme=True)).minimum_reserve
        is None
    )


def test_zero_npr_and_no_benefits() -> None:
    p = Policy("A", 100, 40, 1, 1, 0, completed_months=11)
    a = Assumptions(lambda age: 0.0, 0, 0, renewal_fixed=12)
    flat = Scenario([0.0] * 12, [0.0] * 12)
    exclusion = dict.fromkeys(range(1, 17), flat)
    settings = ReserveParameters(0, 1, 0)
    policies = [BookPolicy(p, a, Parameters())]
    result = book_reserve(policies, exclusion, settings)
    assert result.exclusion_ratio is None
    assert result.minimum_reserve is None
    result = book_reserve(policies, exclusion, settings, {1: flat})
    assert result.minimum_reserve == 0
    assert result.policy_shares is None


def test_scenario_credit_changes_cashflows_and_exclusion_ratio() -> None:
    p = Policy("A", 100, 40, 1, 1, 0, completed_months=10, account_value=100)
    a = Assumptions(lambda age: 0.0, 0, 0)
    # One new asset in month two raises the portfolio return to 10% for that month.
    earned = 1.1**12 - 1
    coupon = 2 * (math.sqrt(1 + 12 * earned) - 1)
    flat = Scenario([0.0] * 12, [0.0] * 12)
    rising = Scenario(flat.coupon_1, [0.0, coupon] + [0.0] * 10)
    exclusion = dict.fromkeys(range(1, 17), flat)
    exclusion[9] = rising
    policies = [BookPolicy(p, a, Parameters(crediting_spread=earned - (1.01**12 - 1)))]
    settings = ReserveParameters(0, 1, 0, alternative_spread=0.01)
    result = book_reserve(policies, exclusion, settings)
    # The baseline account gets 1% and pays 101. Scenario 12 credits the zero floor.
    assert result.exclusion_scenarios[9].cashflows.end == pytest.approx([0, 101])
    assert result.exclusion_scenarios[12].cashflows.end == pytest.approx([0, 100])
    assert result.baseline_benefits == pytest.approx(101 / 1.1)
    assert result.exclusion_ratio == pytest.approx((100 - 101 / 1.1) / (101 / 1.1))
    assert not result.passes_exclusion
    assert result.minimum_reserve is None
