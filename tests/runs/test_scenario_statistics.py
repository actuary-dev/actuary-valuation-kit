import numpy as np
import pytest


@pytest.mark.parametrize(
    ("tail", "cte"),
    [
        ("upper", [[20.0, 5.0], [17.6, 5.0], [14.0, 3.75]]),
        ("lower", [[4.0, 0.0], [11.2, 3.0], [14.0, 3.75]]),
    ],
)
def test_weighted_distribution_uses_partial_tail_mass(tail, cte):
    from avk.runs.scenario_statistics import summarize

    # CTE levels .875, .375 and 0 select 12.5%, 62.5% and 100% of the mass.
    # For the lower tail of the first step the first 25% has value 4.
    values = np.array([[20.0, 0.0], [4.0, 5.0], [16.0, 5.0], [-300.0, 300.0]])
    weights = np.array([0.25, 0.25, 0.5, 0.0])
    actual = summarize(values, weights, (0.0, 0.25, 0.5, 1.0), (0.875, 0.375, 0.0), tail)
    np.testing.assert_allclose(
        actual, [[14.0, 3.75], [4.0, 0.0], [4.0, 0.0], [16.0, 5.0], [20.0, 5.0], *cte]
    )


def test_undefined_results_are_ignored_only_at_zero_probability():
    from avk.runs.scenario_statistics import summarize

    values = np.array([[2.0, np.inf], [4.0, 3.0], [np.nan, -np.inf]])
    actual = summarize(values, np.array([0.5, 0.5, 0.0]), (0.5,), (0.5,), "upper")
    np.testing.assert_array_equal(actual, [[3.0, np.nan], [2.0, np.nan], [4.0, np.nan]])


@pytest.mark.parametrize("weights", [[0.1] * 10, [0.1] * 8 + [0.075, 0.125]])
def test_percentile_includes_a_path_at_the_cumulative_probability_boundary(weights):
    from avk.runs.scenario_statistics import summarize

    values = np.arange(10, dtype=np.float64).reshape(-1, 1)
    assert summarize(values, np.array(weights), (0.8,), (), "upper")[1, 0] == 7.0


def _stats(values, weights, percentiles=(), cte_levels=(), tail="upper"):
    from avk.runs.scenario_statistics import summarize

    column = np.asarray(values, dtype=np.float64).reshape(-1, 1)
    return summarize(column, np.asarray(weights, dtype=np.float64), percentiles, cte_levels, tail)


def test_worked_loss_examples():
    mean, var, es = _stats([0, 20, 100], [0.5, 0.25, 0.25], (0.75,), (0.75,))[:, 0]
    assert (mean, var, es) == (30.0, 20.0, 100.0)
    mean, var, es = _stats([0, 10, 50], [0.6, 0.3, 0.1], (0.8,), (0.8,))[:, 0]
    assert mean == pytest.approx(8.0, rel=1e-12)
    assert var == 10.0
    # The top 20% holds 50 at probability 0.1 and 10 at the boundary's remaining 0.1.
    assert es == pytest.approx(30.0, rel=1e-12)


def test_quantile_reaches_a_decimal_level_despite_binary_rounding():
    # 0.7 + 0.1 rounds below 0.8 in binary; the declared tolerance treats it as reached.
    assert _stats([1, 2, 3], [0.7, 0.1, 0.2], (0.8,))[1, 0] == 2.0
    assert _stats([1, 2, 3], [0.7, 0.1, 0.2], (0.8 + 1e-9,))[1, 0] == 3.0


def test_ties_single_path_and_zero_weight_paths():
    # Tied values straddle the boundary; the top 40% is 9 at 0.25 and 7 at 0.15.
    values, weights = [5, 7, 7, 9], [0.25, 0.25, 0.25, 0.25]
    assert _stats(values, weights, (0.5, 0.6), (0.6,))[1:, 0].tolist() == [7.0, 7.0, 8.25]
    single = _stats([42], [1.0], (0.0, 0.5, 1.0), (0.0, 0.99), "lower")[:, 0]
    assert single.tolist() == [42.0] * 6
    # A zero-weight path changes nothing, even an extreme or undefined one.
    for extra in (1e9, -1e9, np.nan):
        expected = _stats([0, 20, 100], [0.5, 0.25, 0.25], (0.75, 1.0), (0.75,))
        actual = _stats([0, extra, 20, 100], [0.5, 0, 0.25, 0.25], (0.75, 1.0), (0.75,))
        np.testing.assert_array_equal(actual, expected)


def test_reordering_paths_reproduces_the_statistics():
    rng = np.random.default_rng(7)
    values = rng.normal(size=(500, 3)).round(2)
    weights = rng.uniform(size=500)
    weights /= weights.sum()
    expected = _many(values, weights)
    for seed in range(3):
        order = np.random.default_rng(seed).permutation(500)
        actual = _many(values[order], weights[order])
        np.testing.assert_array_equal(actual[1:], expected[1:])
        np.testing.assert_allclose(actual[0], expected[0], rtol=1e-12, atol=1e-14)


def _many(values, weights):
    from avk.runs.scenario_statistics import summarize

    return summarize(values, weights, (0.005, 0.5, 0.995), (0.9, 0.995), "upper")


@pytest.mark.parametrize(
    ("values", "weights", "message"),
    [
        (np.zeros((0, 2)), [], "at least one path"),
        (np.zeros((2, 0)), [0.5, 0.5], "at least one step"),
        (np.zeros(2), [0.5, 0.5], r"\(S, M\)"),
        (np.zeros((2, 1)), [1.0], "one weight per path"),
        (np.zeros((2, 1)), [0.0, 0.0], "sum to one"),
        (np.zeros((2, 1)), [1.0, 1.0], "sum to one"),
        (np.zeros((2, 1)), [0.5, 0.5 + 2e-12], "sum to one"),
        (np.zeros((3, 1)), [0.5, 0.75, -0.25], "finite and nonnegative"),
        (np.zeros((2, 1)), [1.0, np.nan], "finite and nonnegative"),
    ],
)
def test_invalid_paths_and_weights_are_rejected(values, weights, message):
    from avk.runs.scenario_statistics import summarize

    with pytest.raises(ValueError, match=message):
        summarize(values, np.asarray(weights, dtype=np.float64), (0.5,), (0.5,), "upper")


def test_weights_within_the_declared_total_tolerance_are_accepted():
    assert _stats([1, 3], [0.5, 0.5 + 5e-13])[0, 0] == pytest.approx(2.0, rel=1e-12)


@pytest.mark.parametrize(
    ("percentiles", "cte_levels", "tail", "message"),
    [
        ((1.5,), (), "upper", "Percentiles must lie in"),
        ((-0.1,), (), "upper", "Percentiles must lie in"),
        ((True,), (), "upper", "Percentiles must be numbers"),
        ((), (1.0,), "upper", "CTE_Levels must lie in"),
        ((), (np.nan,), "upper", "CTE_Levels must lie in"),
        ((), (), "both", "Tail must be upper or lower"),
    ],
)
def test_invalid_levels_are_rejected(percentiles, cte_levels, tail, message):
    with pytest.raises(ValueError, match=message):
        _stats([1, 2], [0.5, 0.5], percentiles, cte_levels, tail)
