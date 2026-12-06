from dataclasses import replace

import pytest

from .oracle import Basis, Policy, RunOptions, project


@pytest.fixture
def invented():
    policy = Policy(
        reference=101,
        entry_age=32,
        term_years=12,
        payment_years=9,
        premium_mode=4,
        annual_premium=7_200,
        sum_assured=65_000,
        duration=7,
        premiums_paid=3_600,
        opening_bonus=850,
        opening_asset_share=3_000,
    )
    basis = Basis(
        mortality=[0.004 + age * 0.00008 for age in range(1, 116)],
        terminal_rates=[0.01 * max(year - 3, 0) for year in range(31)],
        paid_up_terminal_rates=[0.005 * max(year - 3, 0) for year in range(31)],
        spot_curve=[(1, 0.023), (3, 0.032), (15, 0.045)],
        opening_estate=4_000,
    )
    return policy, basis


@pytest.mark.parametrize("status", ["active", "paid_up", "revived"])
def test_lives_and_bonus(invented, status):
    policy, basis = invented
    result = project(replace(policy, status=status), basis)
    decrements = result.monthly["decrements"]
    bonus = result.monthly["bonus"]
    for name in ("reserving", "be"):
        assert decrements[f"{name}_exhaustiveness"] == pytest.approx([1] * len(bonus["step"]))
        assert decrements[f"{name}_closing_lives"][-1] == 0
    for name in ("reserving", "be", "mc"):
        assert bonus[f"{name}_vested"] == pytest.approx(bonus[f"{name}_closed_form"])


def test_ladder_and_distribution(invented):
    policy, basis = invented
    result = project(policy, basis)
    share = result.monthly["asset_share"]
    assert min(share["cost_spread"]) == 0
    assert max(abs(value) for value in share["ladder_residual"]) < 1e-8
    costs = result.monthly["bonus_cost"]
    for name in ("reserving", "be", "mc"):
        transfer = costs[f"{name}_shareholder_transfer"]
        policyholder = costs[f"{name}_policyholder_cost"]
        assert max(transfer) > 0
        assert transfer == pytest.approx([cost / 9 for cost in policyholder])


def test_neutral_actions_replay_the_existing_projection(invented):
    from .oracle import BonusRule, LapseResponse

    policy, basis = invented
    static = project(policy, basis, RunOptions(stress=7))
    replay = project(
        policy,
        basis,
        RunOptions(
            stress=7,
            bonus_rule=BonusRule(0, 0.01, 0.005, 0, 0.06, 0.001),
            lapse_response=LapseResponse(0, 0, 0.8, 2),
        ),
    )
    for sheet, columns in static.monthly.items():
        assert {name: replay.monthly[sheet][name] for name in columns} == columns, sheet
    assert static.book == replay.book
    assert static.bonus == replay.bonus
    assert static.scenarios == replay.scenarios
    assert static.risk_capital == replay.risk_capital


@pytest.mark.parametrize(
    ("base", "cap", "experience", "expected"),
    [
        (0.040, 0.06, (-0.030,), (0.030,)),
        (0.040, 0.06, (-0.030, 0.004), (0.030, 0.035)),
        (0.040, 0.06, (-0.0035,), (0.038,)),
        (0.010, 0.06, (-0.012, -0.040), (0.004, 0)),
        (0.050, 0.055, (0.008, 0.020), (0.054, 0.055)),
        (0.040, 0.06, (0.0008,), (0.040,)),
    ],
)
def test_oracle_declaration_hand_cases(invented, base, cap, experience, expected):
    from .oracle import BonusRule, monthly_rate

    policy, basis = invented
    policy = replace(policy, duration=120, opening_bonus=0, opening_asset_share=1000)
    basis = replace(
        basis,
        declared_rate=base,
        mortality_scale=0,
        paid_up_lapse=0,
        maintenance_annual=0,
        hurdle_rate=0,
        shareholder_multiple=0,
    )
    reference = monthly_rate(basis.expected_return)
    growth = 1 + reference * (1 - basis.tax_rate)
    returns = [0, *([reference] * 24)]
    latest_balance = 1000
    for index, target in enumerate(experience):
        month = 11 + index * 12
        opening = latest_balance * growth ** (10 if not index else 11)
        guarantee = policy.sum_assured * (1 + expected[0]) if index else policy.sum_assured
        closing = 1000 * growth**month + target * guarantee
        returns[month] = (closing / opening - 1) / (1 - basis.tax_rate)
        latest_balance = closing
    result = project(
        policy,
        basis,
        RunOptions(
            fund_returns=returns,
            bonus_rule=BonusRule(0.5, 0.01, 0.005, 0, cap, 0.001),
            fixed_stress_liabilities=(0,) * 10,
        ),
    )
    for index, (observed, rate) in enumerate(zip(experience, expected, strict=True), 1):
        assert result.monthly["bonus"]["experience"][index * 12] == pytest.approx(
            observed, rel=1e-12
        )
        assert result.monthly["bonus"]["declared_rate"][index * 12] == pytest.approx(
            rate, rel=1e-12
        )


def test_valuation_builds(invented):
    policy, basis = invented
    result = project(policy, basis, RunOptions())
    for name in ("reserving", "be", "mc"):
        cash = result.monthly[f"cashflows_{name}"]
        assert cash["liability"][0] == pytest.approx(
            sum(
                value * factor
                for value, factor in zip(
                    cash["discountable_outgo"], cash["discount_factor"], strict=True
                )
            )
        )
    assert result.mcev["capital_residual"] == pytest.approx(0, abs=1e-8)
    assert result.mcev["value"] == pytest.approx(result.mcev["direct_value"], abs=1e-8)
    ifrs = result.monthly["ifrs17"]
    assert ifrs["fulfilment_cashflows"][0] == pytest.approx(result.ifrs17["discounted_sum"])
