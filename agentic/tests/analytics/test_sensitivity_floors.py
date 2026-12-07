"""Hand-calculated checks of analytics.sensitivity and analytics.floors."""

from __future__ import annotations

import pytest

from avk_agents.analytics.floors import bite, guarantee_cost, monthly_discount_factors
from avk_agents.analytics.sensitivity import (
    asymmetry_ratio,
    convexity,
    directional,
    effective_duration,
    kink_locator,
)

# A liability of 1000 that rises to 1100 when rates fall 1% and falls to 920 when they rise 1%.
V_MINUS, V0, V_PLUS, H = 1100.0, 1000.0, 920.0, 0.01


def test_directional() -> None:
    moves = directional(V_MINUS, V0, V_PLUS)
    assert moves.down == 100.0
    assert moves.up == -80.0


def test_asymmetry_ratio() -> None:
    assert asymmetry_ratio(V_MINUS, V0, V_PLUS) == 1.25  # |100| / |-80|
    assert asymmetry_ratio(V_MINUS, V0, V0) is None


def test_convexity() -> None:
    # (920 + 1100 - 2000) / (1000 x 0.0001) = 20 / 0.1 = 200
    assert convexity(V_MINUS, V0, V_PLUS, H) == pytest.approx(200.0, rel=1e-12)
    assert convexity(V_MINUS, 0.0, V_PLUS, H) is None
    assert convexity(V_MINUS, V0, V_PLUS, 0.0) is None


def test_effective_duration() -> None:
    # (1100 - 920) / (2 x 0.01 x 1000) = 180 / 20 = 9
    assert effective_duration(V_MINUS, V0, V_PLUS, H) == pytest.approx(9.0, rel=1e-12)
    assert effective_duration(V_MINUS, 0.0, V_PLUS, H) is None


def test_kink_locator_finds_a_floor_starting_to_bite() -> None:
    # V = 100 - 10 x s for s <= 0 and flat at 100 above: slope -10 then 0, kink at 0.
    ladder = [(0.02, 100.0), (-0.02, 100.2), (0.0, 100.0), (-0.01, 100.1), (0.01, 100.0)]
    kink = kink_locator(ladder)
    assert kink.shocks == (-0.02, -0.01, 0.0, 0.01, 0.02)
    assert kink.slopes == pytest.approx((-10.0, -10.0, 0.0, 0.0), rel=1e-9)
    assert kink.shock == 0.0
    assert kink.slope_change == pytest.approx(10.0, rel=1e-9)


def test_kink_locator_breaks_ties_at_the_lowest_shock() -> None:
    # Slopes 0, 1, 0: changes +1 at x=1 and -1 at x=2; equal size, so the lower shock wins.
    kink = kink_locator([(0.0, 0.0), (1.0, 0.0), (2.0, 1.0), (3.0, 1.0)])
    assert kink.shock == 1.0
    assert kink.slope_changes == (1.0, -1.0)


def test_kink_locator_needs_three_distinct_shocks() -> None:
    with pytest.raises(ValueError):
        kink_locator([(0.0, 1.0), (1.0, 2.0)])
    with pytest.raises(ValueError):
        kink_locator([(0.0, 1.0), (0.0, 2.0), (1.0, 3.0)])


def test_floor_bite_counts_binding_floors() -> None:
    # Held reserve is max(dcf, 0, floor): policies 1 and 3 are floored.
    held = [50.0, 120.0, 10.0, 80.0]
    unfloored = [-20.0, 120.0, 4.0, 80.0]
    result = bite(held, unfloored)
    assert result.held == 260.0
    assert result.unfloored == 184.0
    assert result.bite == 76.0  # 70 + 0 + 6 + 0
    assert result.binding == 2
    assert result.binding_share == 0.5
    with pytest.raises(ValueError):
        bite([1.0], [1.0, 2.0])


def test_monthly_discount_factors() -> None:
    # A flat 12.68250301319698% a year is 1% a month: 1/1.01 per month.
    rate = 1.01**12 - 1
    end = monthly_discount_factors([rate, rate, rate])
    assert end == pytest.approx((1 / 1.01, 1 / 1.01**2, 1 / 1.01**3), rel=1e-14)
    start = monthly_discount_factors([rate, rate], timing="start")
    assert start == pytest.approx((1.0, 1 / 1.01), rel=1e-14)
    with pytest.raises(ValueError):
        monthly_discount_factors([-1.0])


def test_guarantee_cost() -> None:
    # Two outgo columns over two months, discounted at 0.5 then 0.25:
    # (10 x 0.5 + 20 x 0.25) + (4 x 0.5 + 0 x 0.25) = 5 + 5 + 2 = 12
    assert guarantee_cost([[10.0, 20.0], [4.0, 0.0]], [0.5, 0.25]) == 12.0
    with pytest.raises(ValueError):
        guarantee_cost([[1.0]], [0.5, 0.25])
