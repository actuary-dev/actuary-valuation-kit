"""The arithmetic of the deterministic, stochastic and minimum reserve of VM-20.

Rates are yearly. Arrays have one row per scenario and one column per month. The projected months
run from 1, so column 0 of a cashflow or a growth factor is month 1. docs/united-states.md gives
each formula with its source.
"""

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from avk.outputs.scenario_statistics import summarize
from avk.runtime.errors import InputError

type Array = npt.NDArray[np.float64]

TAIL = 0.7  # the average of the worst 30%
LIMIT = 0.06  # of the stochastic exclusion ratio test
TREASURY_FACTOR = 1.05


@dataclass(frozen=True)
class Cashflows:
    """Outgo less income of the group by month; `benefits` is the part of `end` that is paid to
    policyholders."""

    start: Array
    end: Array
    benefits: Array

    def whole_years(self) -> "Cashflows":
        """The same cashflows to the end of the year of the last one. A shortage can cost more than
        the rate that discounts it, so later years would raise the reserve although nothing is
        owed any more."""
        last = np.flatnonzero((self.start != 0) | (self.end != 0))
        months = 12 * (int(last[-1]) // 12 + 1) if len(last) else 12
        more = max(0, months - len(self.start))
        return Cashflows(
            *(np.pad(part, (0, more))[:months] for part in (self.start, self.end, self.benefits))
        )


def growth(term_rates: Array, starting_yield: float, years: int, spread: float) -> Array:
    """The monthly growth of assets that start as `12 years` equal parts. One part falls due at the
    start of each month from month 2 and is invested again at the Treasury rate plus `spread`.

    `term_rates` holds months 0 to M - 1, and the result months 1 to M."""
    parts = 12 * years
    month = np.arange(1, term_rates.shape[1] + 1)
    bought = np.cumsum(term_rates[:, 1:] + spread, axis=1)
    bought = np.pad(bought, ((0, 0), (1, 0)))  # column t - 1: the sum over parts bought by month t
    held = bought.copy()
    if parts < bought.shape[1]:
        held[:, parts:] -= bought[:, :-parts]
    rate = np.maximum(0.0, 1 - (month - 1) / parts) * starting_yield + held / parts
    if (1 + rate < 1e-9).any():
        raise InputError(
            "The assets lose their whole value in a scenario: correct the yields of the scenario "
            "file, the spread or Starting_Yield"
        )
    result: Array = (1 + rate) ** (1 / 12)
    return result


def discounts(grown: Array) -> tuple[Array, Array]:
    """Discounts to the valuation date from each month's start and end."""
    end = 1 / np.cumprod(grown, axis=1)
    start = np.pad(end[:, :-1], ((0, 0), (1, 0)), constant_values=1.0)
    return start, end


def present_values(flows: Cashflows, grown: Array) -> tuple[Array, Array]:
    """For each scenario, the value of all outgo less income and the value of the benefits."""
    start, end = discounts(grown)
    return (start * flows.start + end * flows.end).sum(axis=1), (end * flows.benefits).sum(axis=1)


def exclusion_ratio(values: dict[int, float], baseline: int, benefits: float) -> float | None:
    """How much the worst scenario adds to the baseline, as a share of the benefits."""
    if benefits <= 0:
        return None
    worst = max(value for scenario, value in values.items() if scenario != baseline)
    return (worst - values[baseline]) / benefits


@dataclass(frozen=True)
class YearEnds:
    """Discounted assets at the valuation date and each year end are `slope x assets - level`,
    where `assets` is the starting amount: one row per scenario, one column per year end."""

    slope: Array
    level: Array

    def reserves(self, assets: float) -> Array:
        """The scenario reserves: the starting assets and the largest discounted shortage."""
        result: Array = assets + (self.level - self.slope * assets).max(axis=1)
        return result


def year_ends(flows: Cashflows, grown: Array, one_year: Array) -> YearEnds:
    """Roll one unit of assets and the cashflows of every scenario to each year end."""
    scenarios, months = grown.shape
    unit, spent = np.ones(scenarios), np.zeros(scenarios)
    discount = np.ones(scenarios)
    slope, level = [unit], [spent]
    for month in range(months):
        if month % 12 == 0:
            discount = discount / (1 + TREASURY_FACTOR * one_year[:, month])
        unit = unit * grown[:, month]
        spent = (spent + flows.start[..., month]) * grown[:, month] + flows.end[..., month]
        if month % 12 == 11:
            slope.append(unit * discount)
            level.append(spent * discount)
    result = YearEnds(np.stack(slope, axis=1), np.stack(level, axis=1))
    if flows.start.ndim == 2:
        # Obligations can end in different years on different paths.
        active = ((flows.start != 0) | (flows.end != 0)).reshape(scenarios, -1, 12).any(axis=2)
        later = np.maximum.accumulate(active[:, ::-1], axis=1)[:, ::-1]
        result.level[:, 1:][~later] = -np.inf
    return result


def worst_average(reserves: Array) -> float:
    weights = np.full(len(reserves), 1 / len(reserves))
    return float(summarize(reserves[:, None], weights, (), (TAIL,), "upper")[1, 0])


def solved_assets(ends: YearEnds, start: float) -> float:
    """The starting assets that equal the average of the worst scenario reserves they lead to.

    That average less the assets starts at or above zero, is convex and falls without limit, so it
    crosses zero once."""

    def gap(assets: float) -> float:
        return worst_average(ends.reserves(assets)) - assets

    if gap(0.0) <= 0:
        return 0.0
    low, high = 0.0, max(start, 1.0)
    while gap(high) > 0:
        low, high = high, 2 * high
        if not math.isfinite(high):
            raise ValueError("No amount of starting assets covers the worst scenarios")
    while high - low > 1e-12 * high and low < (middle := (low + high) / 2) < high:
        low, high = (middle, high) if gap(middle) > 0 else (low, middle)
    return high


def inside_range(assets: float, reserve: float, net_premium_reserve: float) -> bool:
    """Whether assets less the interest maintenance reserve meet VM-20 section 7.D.3."""
    lowest = (0.98 if reserve > 0 else 1.02) * reserve
    return lowest <= assets <= max(1.02 * reserve, net_premium_reserve, 0.0)


def minimum_reserve(net_premium: float, deferred: float, modelled: float | None) -> float:
    """The net premium reserve and the excess of the modelled reserve over it."""
    excess = 0.0 if modelled is None else max(0.0, modelled - (net_premium - deferred))
    return net_premium + excess
