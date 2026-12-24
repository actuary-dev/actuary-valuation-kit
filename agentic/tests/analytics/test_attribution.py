"""Hand-calculated checks of analytics.attribution."""

from __future__ import annotations

import pytest

from avk_agents.analytics.attribution import delta, pct_change, rank_drivers, sequential


def test_delta_is_b_minus_a() -> None:
    assert delta(100.0, 112.5) == 12.5
    assert delta(112.5, 100.0) == -12.5


def test_pct_change_matches_the_engine_convention() -> None:
    assert pct_change(200.0, 230.0) == pytest.approx(15.0, rel=1e-15)  # 30 / 200 x 100
    assert pct_change(-200.0, -230.0) == pytest.approx(15.0, rel=1e-15)  # sign of a, as cases.py
    assert pct_change(0.0, 0.0) == 0.0  # the engine writes 0.0 for no change from zero
    assert pct_change(0.0, 5.0) is None  # a change from zero is undefined, never filled


def test_sequential_movements_telescope() -> None:
    # Opening 1000, then +50 (economic), -20 (demographic), +5 (expense): closing 1035.
    result = sequential(
        [("opening", 1000.0), ("economic", 1050.0), ("demographic", 1030.0), ("expense", 1035.0)]
    )
    assert [(m.name, m.value) for m in result.movements] == [
        ("economic", 50.0),
        ("demographic", -20.0),
        ("expense", 5.0),
    ]
    assert result.total == 35.0
    assert result.residual == 0.0
    assert result.telescopes
    # value class at golden 35, scale 1050: max(1e-5, 1e-6 x 35 + 1e-8 x 1050) = 4.55e-5
    assert result.allowed == pytest.approx(4.55e-5, rel=1e-12)


def test_sequential_residual_is_exactly_rounded() -> None:
    # Movements 0.1 and 0.30000000000000004 - 0.1 = 0.20000000000000004 (both exact here);
    # their exact sum is the closing value, so the exactly rounded residual is zero.
    result = sequential([("s0", 0.0), ("a", 0.1), ("b", 0.30000000000000004)])
    assert result.residual == 0.0


def test_sequential_needs_two_runs() -> None:
    with pytest.raises(ValueError):
        sequential([("only", 1.0)])


def test_rank_drivers_orders_by_size_and_flags_materiality() -> None:
    # Gross movement |60| + |-30| + |8| + |2| = 100; net 40.
    ranking = rank_drivers(
        [("expense", 8.0), ("economic", 60.0), ("other", 2.0), ("demographic", -30.0)],
        materiality=0.05,
    )
    assert [d.name for d in ranking.drivers] == ["economic", "demographic", "expense", "other"]
    assert [d.rank for d in ranking.drivers] == [1, 2, 3, 4]
    assert [d.share for d in ranking.drivers] == [0.6, 0.3, 0.08, 0.02]
    assert [d.material for d in ranking.drivers] == [True, True, True, False]  # 2 < 5% of 100
    assert ranking.gross == 100.0
    assert ranking.net == 40.0
    assert ranking.primary == "economic"
    assert ranking.tied == ()


def test_rank_drivers_reports_a_tie_within_value_tolerance() -> None:
    # 1e9 and 1e9 + 100: the difference 100 is within 1e-6 x 1e9 + 1e-8 x 1e9 = 1010.
    ranking = rank_drivers([("b", 1e9), ("a", -(1e9 + 100.0)), ("c", 1.0)])
    assert ranking.primary is None
    assert ranking.tied == ("a", "b")
    # Equal sizes order by name, so the result does not depend on the input order.
    again = rank_drivers([("y", 5.0), ("x", -5.0)])
    assert [d.name for d in again.drivers] == ["x", "y"]
    assert again.primary is None and again.tied == ("x", "y")


def test_rank_drivers_with_nothing_moving() -> None:
    ranking = rank_drivers([("a", 0.0), ("b", 0.0)])
    assert ranking.primary is None
    assert all(d.share is None and not d.material for d in ranking.drivers)


def test_rank_drivers_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        rank_drivers([])
    with pytest.raises(ValueError):
        rank_drivers([("a", 1.0)], materiality=1.5)
