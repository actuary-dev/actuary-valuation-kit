"""Fixed-order weighted means, quantiles and tail expectations across economic paths.

For one step, sort the positive-weight paths by value, `x(1) <= ... <= x(n)`, with
probabilities `w(k)` and cumulative probabilities `F(k)`:

- `Mean` is the weighted mean `sum(w(k) * x(k))`.
- `P_a` is the inverse-CDF quantile: the smallest `x(k)` with `F(k) >= a`. `P_0` is the
  smallest value and `P_1` the largest. A cumulative probability within `TOLERANCE` below
  `a` counts as reaching it, so weights such as 0.7 and 0.1 reach the level 0.8.
- `CTE_a` averages the probability mass `1 - a` in the chosen tail: the largest values for
  `upper`, the smallest for `lower`. A path straddling the boundary contributes only the
  part of its probability inside the tail, so `CTE_a` is the expected shortfall
  `(sum of x(k) * w(k) above P_a + P_a * (F(P_a) - a)) / (1 - a)` for the upper tail.
  `CTE_0` is the mean.

Paths with zero weight are ignored, including their values. A step where a
positive-weight path is not finite reports missing values. Quantiles and tail expectations
do not depend on the order of the paths; the mean can differ in the last bit.
"""

import math
from collections.abc import Sequence
from typing import Literal

import numpy as np
import numpy.typing as npt

type FloatArray = npt.NDArray[np.float64]
type Tail = Literal["upper", "lower"]

TOLERANCE = 1e-12
"""Absolute tolerance on the total probability and on reaching a quantile level."""


def _cumulative_mass(weights: FloatArray) -> FloatArray:
    """Compensated prefix sums keep roundoff from moving a quantile across a path."""
    cumulative = np.empty_like(weights)
    one = weights.shape[1] == 1  # plain numbers add the same and much faster
    total = 0.0 if one else np.zeros(weights.shape[1])
    correction = 0.0 if one else np.zeros(weights.shape[1])
    for index, weight in enumerate(weights[:, 0].tolist() if one else weights):
        adjusted = weight - correction
        updated = total + adjusted
        correction = (updated - total) - adjusted
        total = updated
        cumulative[index] = total
    return cumulative


def _levels(levels: Sequence[float], name: str, *, closed: bool) -> None:
    for level in levels:
        if isinstance(level, bool) or not isinstance(level, int | float):
            raise ValueError(f"{name} must be numbers")
        if not (0 <= level <= 1 if closed else 0 <= level < 1):
            interval = "[0, 1]" if closed else "[0, 1)"
            raise ValueError(f"{name} must lie in {interval}, not {level!r}")


def path_weights(weights: npt.ArrayLike, count: int) -> FloatArray:
    """Validate one probability per path and return them as float64.

    Weights must be finite and nonnegative, at least one positive, and sum to one within
    `TOLERANCE`.
    """
    array = np.asarray(weights, dtype=np.float64)
    if array.shape != (count,) or not count:
        raise ValueError("Scenario statistics need one weight per path and at least one path")
    if not np.isfinite(array).all() or (array < 0).any():
        raise ValueError("Scenario weights must be finite and nonnegative")
    if not math.isclose(math.fsum(array), 1.0, rel_tol=0, abs_tol=TOLERANCE):
        raise ValueError(f"Scenario weights must sum to one within {TOLERANCE:g}")
    return array


def summarize(
    values: FloatArray,
    weights: FloatArray,
    percentiles: Sequence[float],
    cte_levels: Sequence[float],
    tail: Tail,
) -> FloatArray:
    """Return mean, inverse-CDF quantiles and CTE for each step of an (S, M) array.

    Rows follow the order mean, `percentiles`, `cte_levels`. Raises `ValueError` for an
    empty or misshapen input, invalid weights, levels outside their range or an unknown tail.
    """
    values = np.asarray(values, dtype=np.float64)
    if values.ndim != 2 or not values.shape[1]:
        raise ValueError("Scenario statistics need an (S, M) array with at least one step")
    weights = path_weights(weights, values.shape[0])
    _levels(percentiles, "Percentiles", closed=True)
    _levels(cte_levels, "CTE_Levels", closed=False)
    if tail not in ("upper", "lower"):
        raise ValueError(f"Tail must be upper or lower, not {tail!r}")
    positive = weights > 0
    values = values[positive]
    weights = weights[positive] / math.fsum(weights[positive])
    valid = np.isfinite(values).all(axis=0)
    # Fill invalid steps for the calculation and restore them as missing at the end.
    values[:, ~valid] = 0
    mean = np.add.reduce(values * weights[:, None], axis=0)
    results = [mean]
    if percentiles or cte_levels:
        if (weights == weights[0]).all():
            sorted_values = np.sort(values, axis=0, kind="stable")
            sorted_weights = weights[:, None]  # the same at every step
        else:
            # Order ties by weight too, so the input order of paths cannot change any sum.
            ties = np.broadcast_to(weights[:, None], values.shape)
            order = np.lexsort((ties, values), axis=0)
            sorted_values = np.take_along_axis(values, order, axis=0)
            sorted_weights = weights[order]
        if percentiles:
            cumulative = _cumulative_mass(sorted_weights)
            cumulative[-1] = 1.0
            steps = np.arange(values.shape[1])
            for level in percentiles:
                index = -1 if level == 1 else (cumulative >= level - TOLERANCE).argmax(axis=0)
                results.append(sorted_values[index, steps])

        if cte_levels:
            if tail == "upper":
                # Accumulate from the upper endpoint so small tails avoid subtraction
                # from probabilities near one.
                sorted_values = sorted_values[::-1]
                sorted_weights = sorted_weights[::-1]
            prior_mass = np.empty_like(sorted_weights)
            prior_mass[0] = 0
            prior_mass[1:] = _cumulative_mass(sorted_weights[:-1])
            for level in cte_levels:
                if level == 0:
                    results.append(mean)
                else:
                    mass = 1 - level
                    taken = np.minimum(sorted_weights, np.maximum(mass - prior_mass, 0))
                    results.append(np.add.reduce(sorted_values * (taken / mass), axis=0))
    result = np.stack(results)
    result[:, ~valid] = np.nan
    return result
