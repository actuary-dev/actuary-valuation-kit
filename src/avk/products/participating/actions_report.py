"""Annual best-estimate management actions and the exposures behind them."""

from collections.abc import Mapping

import numpy as np
import polars as pl

from avk.model.emit.common import BLOCK
from avk.model.executor import Array
from avk.outputs.schema import SCENARIO
from avk.products.participating.bindings import CODE

_COLUMNS = {
    "in_force_begin": "be",
    "in_force_end": "be",
    "active_begin": "be",
    "active_end": "be",
    "rb_rate_basis": "be",
    "rb_rate_held": "be",
    "rb_open": "be",
    "rb_vested": "be",
    "pup_rb_stock": "be",
    "bonus_experience": "be",
    "lapse_dyn_mult": "be",
    "bonus_vests": None,
    "policy_month": None,
    "ppt_months": None,
    "sum_assured": None,
}
_TOTALS = (
    "be_lives_in_force",
    "base_bonus_rate",
    "held_bonus_rate",
    "contracts_below_base",
    "contracts_above_base",
    "investment_experience",
    "lapse_multiplier",
    "be_vested_bonus",
    "rate_exposure",
    "experience_exposure",
    "lapse_exposure",
)


def _average(amount: Array, weight: Array) -> Array:
    return np.divide(amount, weight, out=np.full_like(amount, np.nan), where=weight > 0)


class ActionsReport:
    """Policy contributions are added one at a time, in input order, within each logical
    block of policies, and block totals are added in block order. Batch boundaries therefore
    never change a sum, and the state stays one value per path, year and total."""

    columns: Mapping[str, str | None] = _COLUMNS

    def __init__(self, paths: tuple[str, ...], months: int) -> None:
        self.paths = paths
        self.years = (months - 1 + 11) // 12
        self._used = 0
        shape = (len(paths), self.years)
        self._totals = {name: np.zeros(shape) for name in _TOTALS}
        self._block = {name: np.zeros(shape) for name in _TOTALS}

    def add(self, grids: Mapping[str, Array]) -> None:
        policies = grids["in_force_end"].shape[1]
        first = 0
        while first < policies:
            take = min(BLOCK - self._used, policies - first)
            end = first + take
            self._add_policies({name: a[:, first:end, :] for name, a in grids.items()})
            self._used += take
            if self._used == BLOCK:
                self._flush()
            first = end

    def _add_policies(self, grids: Mapping[str, Array]) -> None:
        for year in range(self.years):
            months = slice(1 + year * 12, 13 + year * 12)

            def during(name: str, window: slice = months) -> Array:
                return grids[name][:, :, window]

            def closing(name: str) -> Array:
                return during(name)[:, :, -1]

            active = closing("active_end")
            eligible = (active > 0) & (closing("policy_month") <= closing("ppt_months"))
            base, held = closing("rb_rate_basis"), closing("rb_rate_held")
            vested = closing("rb_vested")
            rate_weight = eligible * active * (closing("sum_assured") + vested)
            anniversaries = (during("bonus_vests") > 0) & (during("active_begin") > 0)
            guarantee = anniversaries * (during("sum_assured") + during("rb_open"))
            lives = during("in_force_begin")
            values = (
                closing("in_force_end"),
                rate_weight * base,
                rate_weight * held,
                eligible & (held < base),
                eligible & (held > base),
                (guarantee * during("bonus_experience")).sum(axis=2),
                (lives * during("lapse_dyn_mult")).sum(axis=2),
                active * vested + closing("pup_rb_stock"),
                rate_weight,
                guarantee.sum(axis=2),
                lives.sum(axis=2),
            )
            for name, value in zip(_TOTALS, values, strict=True):
                # cumsum adds sequentially, so the running total ignores where batches split.
                running = np.concatenate((self._block[name][:, year, None], value), axis=1)
                self._block[name][:, year] = np.cumsum(running, axis=1)[:, -1]

    def _flush(self) -> None:
        for name, block in self._block.items():
            self._totals[name] += block
            block.fill(0.0)
        self._used = 0

    def tables(self) -> Mapping[str, pl.DataFrame]:
        self._flush()
        totals = self._totals
        frame = pl.DataFrame(
            {
                SCENARIO: np.repeat(self.paths, self.years),
                "Projection_Year": np.tile(np.arange(1, self.years + 1), len(self.paths)),
                "be_lives_in_force": totals["be_lives_in_force"].ravel(),
                "base_bonus_rate": _average(
                    totals["base_bonus_rate"], totals["rate_exposure"]
                ).ravel(),
                "held_bonus_rate": _average(
                    totals["held_bonus_rate"], totals["rate_exposure"]
                ).ravel(),
                "contracts_below_base": totals["contracts_below_base"].astype(np.int64).ravel(),
                "contracts_above_base": totals["contracts_above_base"].astype(np.int64).ravel(),
                "investment_experience": _average(
                    totals["investment_experience"], totals["experience_exposure"]
                ).ravel(),
                "lapse_multiplier": _average(
                    totals["lapse_multiplier"], totals["lapse_exposure"]
                ).ravel(),
                "be_vested_bonus": totals["be_vested_bonus"].ravel(),
            }
        )
        return {f"{CODE}_actions": frame}
