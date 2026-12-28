from math import isclose
from unittest import TestCase

from second_balance import (
    balance,
    basic_own_funds,
    best_estimate_steps,
    growth,
    joined_rates,
    movement,
    tiers,
)


def test_balance():
    debt = (2, 3, 1)
    # Assets 70 + 30 + 20 + 8 + 4 = 132. Unit-linked G includes 20 of units.
    # Liabilities 60 + 22 - 5 + 7 + 3 + 9 + 6 = 102. Excess 132 - 102 = 30.
    assert balance([70, 30], 20, 8, 0, 4, [60, 22, -5], 7, 3, 9, debt) == (132, 102, 30)
    # Replacing the liability of 3 with an asset of 2 raises excess by 5.
    assert balance([70, 30], 20, 8, 2, 4, [60, 22, -5], 7, 0, 9, debt) == (134, 99, 35)


def test_basic_own_funds():
    # 30 + (2 + 3 + 1) - 4 - 5 = 27
    assert basic_own_funds(30, (2, 3, 1), 4, 5) == 27


def test_tiers():
    # U = 95 - 2 - 3 - 10 = 80. Only 80/4 = 20 of R counts.
    # T3 = 7 + 10 = 17. T2 leaves 50 - 42 = 8 of the joint allowance.
    # MCR admits 40/5 = 8 of T2.
    assert tiers(95, 2, 3, 10, (30, 42, 7), 100, 40) == dict(
        U=80,
        R=30,
        T2=42,
        T3=17,
        tier_1=100,
        tier_2_scr=42,
        tier_3_scr=8,
        tier_2_mcr=8,
        scr_ratio=150 / 100,
        mcr_ratio=108 / 40,
    )


def test_tier_limits():
    # U = 5 - 10 = -5. No R qualifies. T2 uses all 100/2 = 50.
    result = tiers(5, 0, 0, 10, (4, 60, 9), 100, 40)
    assert result["tier_1"] == -5
    assert result["tier_2_scr"] == 50
    assert result["tier_3_scr"] == 0
    # With T2 of 2, T3 is limited to 15% of 100. All 4 of R fit within 80/4.
    result = tiers(80, 0, 0, 0, (4, 2, 20), 100, 40)
    assert result["tier_1"] == 84
    assert result["tier_3_scr"] == 15
    assert result["tier_2_mcr"] == 2


def test_joined_rates():
    i0 = [0, 0.01, 0.02, 0.03]
    i1 = [0, -0.01, 0.04]
    # Two opening months followed by months 1 and 2 of the closing curve.
    assert joined_rates(i0, i1, 2, 4) == [0, 0.01, 0.02, -0.01, 0.04]
    assert joined_rates(i0, i1, 0, 2) == i1
    assert joined_rates(i0, i1, 2, 1) == [0, 0.01]


def test_growth():
    # 1.10 x 0.95 = 1.045. No months gives a factor of 1.
    assert isclose(growth([0, 0.10, -0.05, 0.02], 2), 1.045)
    assert growth([0], 0) == 1


def test_best_estimate_steps():
    # 80 x 1.125 = 90. Gains are 80 - 90, 90 - 84, 84 - 82, -3 and 82 - 78.
    assert best_estimate_steps(80, 84, 82, 1.125, 3, 78) == dict(
        interest=-10,
        cashflows=6,
        curve=2,
        new=-3,
        experience=4,
    )


def test_movement():
    # Opening 150 - 20 - 80 - 2 - 5 - 3 = 40. Closing 162 - 25 - 81 - 3 - 3 - 4 = 46.
    opening = dict(own_funds=40, assets=150, units=20, N=80, default_adjustment=2, RM=5, other=-3)
    closing = dict(own_funds=46, assets=162, units=25, N=81, default_adjustment=3, RM=3, other=-4)
    steps = dict(interest=-10, cashflows=6, curve=2, new=-3, experience=4)
    # N contributes 80 - 81 = -1. Overall -1 - 1 + 2 + (12 - 5) - 1 = 6.
    assert movement(opening, closing, steps) == [
        ("opening", 40),
        ("expected interest", -10),
        ("expected cashflows", 6),
        ("change of the curve", 2),
        ("new policies", -3),
        ("experience and basis", 4),
        ("default adjustment", -1),
        ("risk margin", 2),
        ("assets of the company", 7),
        ("everything else", -1),
        ("closing", 46),
    ]
    # Tolerance on 6 is 0.000006, so 0.000005 passes and 0.000007 fails.
    movement(opening, dict(closing, own_funds=46.000005), steps)
    with TestCase().assertRaises(ValueError):
        movement(opening, dict(closing, own_funds=46.000007), steps)
    # With no change, a residual of 0.000001 exceeds the relative tolerance of zero.
    with TestCase().assertRaises(ValueError):
        movement(opening, opening, dict(steps, interest=-9 + 0.000001))
