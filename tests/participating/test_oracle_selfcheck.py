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
