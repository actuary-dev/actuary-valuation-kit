"""Participating maturity costs across paths and the two TVOG measures."""

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.model.data import ScenarioSet
from avk.model.emit.common import BLOCK
from avk.outputs.scenario_statistics import summarize
from avk.outputs.schema import SCENARIO
from avk.runtime.errors import InputError

POLICY = "Policy_Number"
COSTS = ("cost_of_guarantee", "cost_of_smoothing")
SLICES = (
    *COSTS,
    "discounted_guarantee_cost",
    "vif_before_tvog",
    "mcev_before_tvog",
    "payout_within_target",
)


def _portfolio(values: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    total = np.zeros(values.shape[0])
    for start in range(0, values.shape[1], BLOCK):
        total += np.add.reduce(values[:, start : start + BLOCK], axis=1)
    return total


def par_supportability(
    scenarios: ScenarioSet, step_zero: pl.DataFrame, *, central_id: str | None = None
) -> pl.DataFrame:
    """Summarise one step-zero row per policy per path, then append a portfolio row.

    The supplied frame needs the policy and scenario identifiers and the six opening
    values in SLICES. The central path comes from library metadata or the explicit ID.
    The total's worst case is the maximum of the portfolio amounts on individual paths.
    """
    central = central_id if central_id is not None else scenarios.provenance.get("central_id")
    if central not in scenarios.ids:
        raise InputError("Participating supportability requires a marked central scenario")
    required = {SCENARIO, POLICY, *SLICES}
    if missing := required - set(step_zero.columns):
        raise InputError(f"Participating supportability is missing columns {sorted(missing)}")
    frame = step_zero.select(SCENARIO, POLICY, *SLICES).with_columns(
        pl.col(SCENARIO, POLICY).cast(pl.String)
    )
    if set(frame[SCENARIO]) != set(scenarios.ids) or frame[POLICY].null_count():
        raise InputError("Participating supportability needs the same policies on every path")
    central_rows = frame.filter(pl.col(SCENARIO) == central)
    policies = central_rows.select(POLICY)
    if policies[POLICY].is_duplicated().any():
        raise InputError("Participating supportability needs one row per policy per path")
    ordered = []
    for label in scenarios.ids:
        rows = frame.filter(pl.col(SCENARIO) == label)
        if rows.height != policies.height or rows[POLICY].is_duplicated().any():
            raise InputError("Participating supportability needs one row per policy per path")
        values = policies.join(rows, on=POLICY, how="left", maintain_order="left")
        numbers = values.select(pl.col(*SLICES).cast(pl.Float64)).to_numpy()
        if not np.isfinite(numbers).all():
            raise InputError(
                "Participating supportability needs finite values for every policy and path"
            )
        ordered.append(numbers.T)
    path_values = dict(zip(SLICES, np.stack(ordered, axis=1), strict=True))
    return _summarize(scenarios, scenarios.ids.index(central), policies[POLICY], path_values)


def _summarize(
    scenarios: ScenarioSet,
    central: int,
    policies: pl.Series,
    path_values: dict[str, npt.NDArray[np.float64]],
) -> pl.DataFrame:
    columns = {
        POLICY: policies.clone().append(pl.Series(POLICY, [None], dtype=pl.String)),
        "is_total": pl.Series([False] * len(policies) + [True]),
    }

    def with_total(values: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        return np.column_stack((values, _portfolio(values)))

    def mean(values: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        return np.asarray(
            summarize(values, scenarios.weights, (), (), "upper")[0], dtype=np.float64
        )

    for cost in COSTS:
        paths = with_total(path_values[cost])
        for index, label in enumerate(scenarios.ids):
            name = f"{cost}_path_{label}"
            columns[name] = pl.Series(paths[index])
        columns[f"{cost}_mean"] = pl.Series(mean(paths))
        columns[f"{cost}_worst"] = pl.Series(paths.max(axis=0))

    guarantee = with_total(path_values["cost_of_guarantee"])
    tvog = mean(guarantee) - guarantee[central]
    discounted = with_total(path_values["discounted_guarantee_cost"])
    columns["tvog"] = pl.Series(tvog)
    columns["tvog_discounted"] = pl.Series(mean(discounted) - discounted[central])
    for name in ("vif", "mcev"):
        before = with_total(path_values[f"{name}_before_tvog"])[central]
        columns[f"{name}_after_tvog"] = pl.Series(before - tvog)
    within = with_total(path_values["payout_within_target"])[central]
    columns["p10_within_target"] = pl.Series(within.astype(np.int64))
    bites = (guarantee[central, :-1] == 0) & (guarantee[:, :-1].max(axis=0) > 0)
    columns["p11_guarantee_bites"] = pl.Series(np.append(bites, bites.any()))
    return pl.DataFrame(columns)
