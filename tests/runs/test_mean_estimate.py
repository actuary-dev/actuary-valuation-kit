import math

import numpy as np
import pytest


def estimate(values, weights, units):
    from avk.runs.scenario_statistics import mean_estimate

    return mean_estimate(np.array(values), np.array(weights), units)


def test_pair_error_can_exceed_the_independent_path_error():
    values = [119026.79, 126100.61, 139389.02, 146462.84]
    weights = [0.25] * 4
    paired = estimate(values, weights, (0, 0, 1, 1))
    assert paired.mean == math.fsum(w * v for w, v in zip(weights, values, strict=True))
    assert paired.standard_error == pytest.approx(10181.115, rel=1e-12)
    assert paired.units == 2 and paired.paths_per_unit == 2 and paired.reason is None
    naive = estimate(values, weights, (0, 1, 2, 3))
    assert naive.standard_error == pytest.approx(6222.67, rel=0, abs=0.005)


def test_negative_dependence_can_reduce_the_error():
    values = [0, 10, 12, 2]
    weights = [0.25] * 4
    paired = estimate(values, weights, (0, 0, 1, 1))
    assert paired.standard_error == 1.0  # Pair means 5 and 7.
    independent = estimate(values, weights, (0, 1, 2, 3))
    assert independent.standard_error == pytest.approx(math.sqrt(104 / 12))


def test_independent_and_perfectly_antithetic_paths():
    values = np.array([3.0, 11.0, 5.0, 9.0])
    weights = [0.25] * 4
    independent = estimate(values, weights, (0, 1, 2, 3))
    assert independent.standard_error == pytest.approx(values.std(ddof=1) / 2)
    assert estimate(values, weights, (0, 0, 1, 1)).standard_error == 0
    assert estimate([0.05, 0.15] * 3, [1 / 6] * 6, (0, 0, 1, 1, 2, 2)).standard_error == 0


@pytest.mark.parametrize(
    "weights, units, count, size, reason",
    [
        ([1.0], (), None, None, "single path"),
        ([0.5, 0.5], (), None, None, "sampling design"),
        ([0.5, 0.5], (8, 8), 1, 2, "one independent simulation unit"),
        ([0.5, np.nextafter(0.5, 1)], (0, 1), 2, 1, "unequal path weights"),
        ([0.25] * 4, (0, 0, 0, 1), 2, None, "different numbers of paths"),
    ],
)
def test_unsupported_sampling_designs(weights, units, count, size, reason):
    result = estimate([2.0] * len(weights), weights, units)
    assert result.mean == math.fsum(w * 2 for w in weights)
    assert result.standard_error is None
    assert (result.units, result.paths_per_unit) == (count, size)
    assert reason in result.reason and result.reason.endswith(".")


def test_whole_unit_permutations_and_tiles_that_split_units():
    values = np.array([1e16, -1e16, 7, 3, 6, -2])
    weights = np.full(6, 1 / 6)
    units = (3, 3, 9, 9, 1, 1)
    whole = estimate(values, weights, units)
    order = [4, 5, 0, 1, 2, 3]
    assert estimate(values[order], weights, tuple(units[i] for i in order)) == whole
    # Reassemble path results after a tile boundary cuts the second unit.
    assert (
        estimate(
            np.concatenate((values[:3], values[3:])),
            np.concatenate((weights[:3], weights[3:])),
            units[:3] + units[3:],
        )
        == whole
    )
