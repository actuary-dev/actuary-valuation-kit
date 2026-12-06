"""Fixed-order reductions of portfolio values across economic scenarios."""

import math

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.model.data import ScenarioSet
from avk.outputs.scenario_statistics import Tail as Tail
from avk.outputs.scenario_statistics import summarize as summarize
from avk.outputs.schema import SCENARIO

UL_TVOG_COLUMNS = ("MCEV_pvfp_MC", "MCEV_bel_MC", "MCEV_vif_MC")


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
