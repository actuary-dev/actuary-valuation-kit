"""Hand-calculated checks of analytics.waterfall, analytics.identities and analytics.ratios."""

from __future__ import annotations

import pytest

from avk_agents.analytics.identities import check_sum, seriatim_matches_aggregate
from avk_agents.analytics.ratios import book_ratio, implied_denominator
from avk_agents.analytics.waterfall import check_rollforward


def test_rollforward_adds_a_release_stored_as_a_negative_movement() -> None:
    # 1000 + 200 (new business) + 30 (interest) - 150 (release) = 1080.
    check = check_rollforward(
        1000.0, [("new_business", 200.0), ("interest", 30.0), ("release", -150.0)], 1080.0
    )
    assert check.implied_closing == 1080.0
    assert check.residual == 0.0
    assert check.closes
    # A release entered with the wrong sign is not silently corrected.
    wrong = check_rollforward(1000.0, [("release", 150.0)], 850.0)
    assert wrong.residual == 300.0
    assert not wrong.closes


def test_rollforward_tolerance_is_the_value_class() -> None:
    # golden = scale = 1e8 + 101: 1e-6 x 100000101 + 1e-8 x 100000101 = 101.00010201.
    inside = check_rollforward(1e8, [("experience", 0.0)], 1e8 + 101.0)
    outside = check_rollforward(1e8, [("experience", 0.0)], 1e8 + 102.0)
    assert inside.allowed == pytest.approx(101.00010201, rel=1e-12)
    assert inside.closes and not outside.closes
    # Small balances use the 1e-5 money floor; non-monetary ones do not.
    assert check_rollforward(0.0, [("x", 0.0)], 9e-6).closes
    assert not check_rollforward(0.0, [("x", 0.0)], 9e-6, monetary=False).closes


def test_check_sum_ul_reserve_identity() -> None:
    # total = unit + non-unit: 1500 = 1200 + 300; residual exactly 0.
    check = check_sum(1500.0, [1200.0, 300.0])
    assert check.component_sum == 1500.0
    assert check.residual == 0.0 and check.holds
    broken = check_sum(1500.0, [1200.0, 290.0])
    assert broken.residual == 10.0 and not broken.holds


def test_check_sum_residual_is_free_of_summation_error() -> None:
    # Left to right, 1e16 + 1.0 rounds to 1e16, so total - (1e16 + 1.0) gives 2.0; the
    # exactly rounded residual is 1.
    check = check_sum(1e16 + 2.0, [1e16, 1.0])
    assert check.residual == 1.0


def test_check_sum_needs_components() -> None:
    with pytest.raises(ValueError):
        check_sum(1.0, [])


def test_seriatim_matches_aggregate() -> None:
    assert seriatim_matches_aggregate([10.0, 20.5, 30.25], 60.75).holds
    assert not seriatim_matches_aggregate([10.0, 20.5, 30.25], 61.75).holds


def test_book_ratio_is_never_an_average_of_ratios() -> None:
    # docs/output-conventions.md: amounts 200 and 600 over eligible lives 1 and 3 give 200.
    assert book_ratio([200.0, 600.0], [1.0, 3.0]) == 200.0
    # The average of the ratios (200 and 200) and their sum (400) are both wrong in general:
    assert book_ratio([100.0, 600.0], [1.0, 3.0]) == 175.0  # not (100 + 200) / 2 = 150


def test_book_ratio_is_undefined_without_eligible_lives() -> None:
    assert book_ratio([5.0], [0.0]) is None
    with pytest.raises(ValueError):
        book_ratio([], [1.0])


def test_implied_denominator() -> None:
    assert implied_denominator(800.0, 200.0) == 4.0
    assert implied_denominator(800.0, 0.0) is None
    assert implied_denominator(800.0, float("nan")) is None
