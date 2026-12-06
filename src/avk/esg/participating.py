"""Deterministic scenario library for a participating fund."""

from collections.abc import Sequence

import numpy as np
import numpy.typing as npt

from avk.inputs.par_scenario_paths import PathDefinition
from avk.model.data import ScenarioSet
from avk.runtime.errors import InputError


def _monthly(annual: float, name: str) -> float:
    if not np.isfinite(annual) or annual <= -1:
        raise InputError(f"{name}: annual effective rate must exceed -1 and be finite")
    return float((1 + annual) ** (1 / 12) - 1)


def par_scenarios(
    base: ScenarioSet,
    paths: Sequence[PathDefinition],
    *,
    gross_return: float,
    equity_weight: float,
    investment_expense: float,
) -> ScenarioSet:
    if len(base.ids) != 1 or not 0 <= equity_weight <= 1:
        raise InputError(
            "Participating scenarios require one base path and equity weight in [0, 1]"
        )
    count = len(paths)
    variables = {name: np.repeat(values, count, axis=0) for name, values in base.variables.items()}
    returns, inflation = variables["par_fund_return"], variables["expense_inflation_add"]
    returns.fill(0)
    inflation.fill(0)
    net = gross_return - investment_expense
    for index, path in enumerate(paths):
        name, kind, size = path["name"], path["kind"], path["size"]
        annual = net
        if size is not None:
            if kind == "equity_shift":
                annual += equity_weight * size
            elif kind == "fixed_income_shift":
                annual += (1 - equity_weight) * size
            elif kind == "flat":
                annual = size
            elif kind == "inflation":
                annual += size
        returns[index, 1:] = _monthly(annual, name)
        if kind == "crash" and returns.shape[1] > 1:
            years = path["recovery_years"]
            assert size is not None and years is not None
            loss = size * equity_weight
            returns[index, 1] = -loss
            returns[index, 2 : 12 * years + 2] = _monthly(net + loss / years, name)
        if kind == "inflation":
            addition = path["expense_inflation_add"]
            assert addition is not None
            inflation[index, 1:] = _monthly(addition, name)
    ids = tuple(str(path["id"]) for path in paths)
    central = next(str(path["id"]) for path in paths if path["kind"] == "central")
    return ScenarioSet(
        variables,
        ids,
        np.full(count, 1 / count),
        "deterministic",
        {**base.provenance, "central_id": central},
        (0,) * count,
    )


def asset_class_to_fund(
    monthly_returns: npt.ArrayLike, weights: npt.ArrayLike, investment_expense: float
) -> npt.NDArray[np.float64]:
    """Convert (path, month, asset) returns, with month zero reserved for valuation."""
    returns = np.asarray(monthly_returns, dtype=np.float64)
    mix = np.asarray(weights, dtype=np.float64)
    if returns.ndim != 3 or not all(returns.shape) or mix.shape != (returns.shape[2],):
        raise InputError("Asset paths must be (path, month, asset) with one weight per asset")
    if not np.isfinite(mix).all() or (mix < 0).any() or abs(float(mix.sum()) - 1) > 1e-12:
        raise InputError("Asset weights must be finite, nonnegative and sum to one")
    if not np.isfinite(returns).all() or (returns < -1).any() or (returns[:, 0, :] != 0).any():
        raise InputError("Asset returns must be finite, at least -1 and zero at month zero")
    if not 0 <= investment_expense <= 1:
        raise InputError("Investment expense must be in [0, 1]")
    annual = ((1 + returns[:, 1:, :]) ** 12 - 1) @ mix - investment_expense
    if not np.isfinite(annual).all() or (annual <= -1).any():
        raise InputError("Net annual fund returns must be finite and exceed -1")
    fund = np.zeros(returns.shape[:2])
    fund[:, 1:] = (1 + annual) ** (1 / 12) - 1
    return fund
