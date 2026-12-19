"""Fixed-order reductions of portfolio values across economic scenarios."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.model.data import ScenarioSet
from avk.outputs.scenario_statistics import Tail as Tail
from avk.outputs.scenario_statistics import summarize as summarize
from avk.outputs.schema import SCENARIO

UL_TVOG_COLUMNS = ("MCEV_pvfp_MC", "MCEV_bel_MC", "MCEV_vif_MC")


@dataclass(frozen=True)
class MeanEstimate:
    """A probability-weighted mean over paths and the precision its sampling design supports."""

    mean: float
    standard_error: float | None
    units: int | None
    paths_per_unit: int | None
    reason: str | None


def mean_estimate(
    values: npt.ArrayLike, weights: npt.ArrayLike, units: Sequence[int]
) -> MeanEstimate:
    """Estimate a path mean and its sampling error from equally weighted, equal-sized units."""
    path_values = np.asarray(values, dtype=np.float64)
    path_weights = np.asarray(weights, dtype=np.float64)
    mean = math.fsum(path_weights * path_values)
    groups: dict[int, list[float]] = {}
    if units:
        for unit, value in zip(units, path_values, strict=True):
            groups.setdefault(unit, []).append(float(value))
    count = len(groups) or None
    sizes = {len(group) for group in groups.values()}
    size = sizes.pop() if len(sizes) == 1 else None
    if len(path_values) == 1:
        reason = "The scenario set contains a single path."
    elif count is None:
        reason = "The scenario source does not state its sampling design."
    elif count == 1:
        reason = "The scenario set contains only one independent simulation unit."
    elif not np.all(path_weights == path_weights[0]):
        reason = "The scenario set has unequal path weights."
    elif size is None:
        reason = "The simulation units contain different numbers of paths."
    else:
        unit_means = [math.fsum(group) / size for group in groups.values()]
        origin = min(unit_means)
        offsets = [value - origin for value in unit_means]
        center = math.fsum(offsets) / count
        variance = math.fsum((offset - center) ** 2 for offset in offsets) / (count - 1)
        return MeanEstimate(mean, math.sqrt(variance) / math.sqrt(count), count, size, None)
    return MeanEstimate(mean, None, count, size, reason)


def tvog(scenarios: ScenarioSet, path_values: npt.ArrayLike, certainty_equivalent: float) -> float:
    """Weighted risk-neutral present value less the deterministic reference-forward value.

    Supply one PV per scenario in `scenarios.ids` order. Use the same portfolio,
    quantity, valuation step and non-economic assumptions for both projections.
    """
    if scenarios.measure != "risk_neutral":
        raise ValueError("TVOG requires risk_neutral scenarios")
    values = np.asarray(path_values, dtype=np.float64)
    if values.shape != scenarios.weights.shape:
        raise ValueError("TVOG requires one present value per scenario")
    mean = float(summarize(values[:, None], scenarios.weights, (), (), "upper")[0, 0])
    if not math.isfinite(mean) or not math.isfinite(certainty_equivalent):
        raise ValueError("TVOG requires a finite reference PV and finite positive-weight path PVs")
    return mean - certainty_equivalent


def ul_tvog(
    scenarios: ScenarioSet, path_aggregate: pl.DataFrame, reference_aggregate: pl.DataFrame
) -> dict[str, float]:
    """Compare step-0 UNIT_LINKED PVFP, BEL and VIF with their certainty equivalents.

    Supply the aggregate outputs for the same book, valuation date, case and assumptions.
    The risk-neutral run uses `mc_fund_return_source = 1`. The reference is a single
    certainty-equivalent path. Results retain the output columns' signs.
    """
    step = "Projection_Step"
    required = {step, *UL_TVOG_COLUMNS}
    if not required.union({SCENARIO}).issubset(path_aggregate.columns) or not required.issubset(
        reference_aggregate.columns
    ):
        raise ValueError("UNIT_LINKED TVOG requires the MCEV aggregate output columns")
    paths = path_aggregate.filter(pl.col(step) == 0)
    positions = {name: i for i, name in enumerate(paths[SCENARIO].cast(pl.String))}
    if paths.height != len(scenarios.ids) or positions.keys() != set(scenarios.ids):
        raise ValueError("UNIT_LINKED TVOG requires one row at step 0 for every scenario")
    reference = reference_aggregate.filter(pl.col(step) == 0)
    if reference.height != 1:
        raise ValueError("UNIT_LINKED TVOG requires one step-0 reference row")

    columns = [pl.col(name).cast(pl.Float64) for name in UL_TVOG_COLUMNS]
    ordered = paths.select(columns).to_numpy()[[positions[name] for name in scenarios.ids]]
    ce = reference.select(columns).to_numpy()[0]
    return {
        name: tvog(scenarios, ordered[:, i], float(ce[i])) for i, name in enumerate(UL_TVOG_COLUMNS)
    }
