"""Residual additions of a whole book: `illustration.project` on columns.

`project(case, gross, risk_charges=False, residual=True)` rolls one life at a time. Here each
array holds one value per policy, and one compiled loop repeats the scalar roll's operations
in the same order, so the additions have the same bits.
"""

from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import Any

import numba
import numpy as np
import numpy.typing as npt
import polars as pl

from avk.model.data import Table
from avk.products.unit_linked.bindings import MAX_FUND_SLOTS
from avk.products.unit_linked.compliance_inputs import schedule_for
from avk.products.unit_linked.illustration import (
    FIRST_ADDITION_YEAR,
    FIRST_MEASUREMENT_YEAR,
    Gross,
)

Array = npt.NDArray[np.float64]
PART = 128  # policies rolled together on one thread
RATES = ("pac_rate", "admin", "loyalty_rate", "booster_rate", "riy_cap")


def _total(slots: Array) -> Array:
    """The sum over fund slots with the rounding of Python's `sum`, which carries the error
    of each addition and adds it at the end."""
    return np.array([sum(column) for column in slots.T.tolist()])


def _roll(
    instalment: Array,
    due: npt.NDArray[np.bool_],
    full: npt.NDArray[np.bool_],
    norm: Array,
    fund_charge: Array,
    rebalance: npt.NDArray[np.bool_],
    terms: npt.NDArray[np.int64],
    pac_rate: Array,
    admin: Array,
    loyalty: Array,
    on_average: npt.NDArray[np.bool_],
    annual_premium: Array,
    booster: Array,
    guaranteed: Array,
    growth: float,
    wanted: Array,
    result: Array,
) -> None:
    """Each policy's months in order. `norm` and `fund_charge` are (policies, slots), `due` is
    (policies, months), and the rest (policies,) or (policies, years)."""

    def total_of(values: Array) -> float:  # Python's `sum`, as in `_total`
        high, low = values[0], 0.0
        for value in values[1:]:
            added = high + value
            if abs(high) >= abs(value):
                low += (high - added) + value
            else:
                low += (value - added) + high
            high = added
        whole: float = high + low if np.isfinite(low) else high
        return whole

    slots = norm.shape[1]
    funds, after = np.zeros(slots), np.zeros(slots)
    for p in range(len(terms)):
        funds[:] = 0.0
        total = 0.0
        for y in range(terms[p]):
            year_sum = 0.0
            for m in range(12):
                premium = instalment[p] * due[p, 12 * y + m]
                net = premium - premium * pac_rate[p, y]
                again = rebalance[p] and m == 0 and y > 0
                for k in range(slots):
                    opening = total * norm[p, k] if again else funds[k]
                    after[k] = opening + net * norm[p, k]
                base = total_of(after)
                charge = admin[p, y]
                keep = 1.0 - charge / base if base > charge and base > 0 else 0.0
                for k in range(slots):
                    after[k] = after[k] * keep
                if m < 11:
                    for k in range(slots):
                        grown = after[k] * growth
                        funds[k] = grown - grown * fund_charge[p, k]
                    total = total_of(funds)
                    year_sum = year_sum + total
                    continue
                left = total_of(after)
                average = (year_sum + left) / 12
                addition = 0.0
                if full[p, y]:
                    addition = loyalty[p, y] * (average if on_average[p] else annual_premium[p])
                addition = addition + booster[p, y] * average + guaranteed[p]
                for k in range(slots):
                    share = after[k] / left if left > 0 else norm[p, k]
                    grown = (after[k] + addition * share) * growth
                    funds[k] = grown - grown * fund_charge[p, k]
                total = total_of(funds)
                added = wanted[p, y] - total
                if added > 0:
                    for k in range(slots):
                        funds[k] = funds[k] + added * norm[p, k]
                    total = total_of(funds)
                    result[p, y] = added


@lru_cache(maxsize=1)
def _compiled() -> Any:
    """`_roll`, compiled on first use and kept in the kernel cache."""
    return numba.njit(cache=True, nogil=True, error_model="numpy")(_roll)


def _slots(frame: pl.DataFrame) -> tuple[Array, Array]:
    """Allocations and fund charges of the slots that receive premiums, first slots first."""
    numbers = range(1, MAX_FUND_SLOTS + 1)
    shares, charges = (
        np.stack([frame[f"Fund_{k}_{name}"].cast(pl.Float64).to_numpy() for k in numbers])
        for name in ("Allocation", "FMC")
    )
    order = np.argsort(~(shares > 0), axis=0, kind="stable")
    used = int((shares > 0).sum(axis=0).max())
    shares = np.take_along_axis(np.where(shares > 0, shares, 0.0), order, axis=0)[:used]
    charges = np.take_along_axis(charges, order, axis=0)[:used]
    monthly = {c: 1 - (1 - c) ** (1 / 12) for c in np.unique(charges).tolist()}
    return shares, np.array([[monthly[c] for c in row] for row in charges.tolist()])


def residual_additions(frame: pl.DataFrame, tables: Mapping[str, Table], gross: Gross) -> Array:
    """The addition at the end of each policy year (one row per policy, year 1 first; zero
    after the term), on the basis without risk charges, for prepared policies whose variant
    has the feature and whose funds receive premiums."""

    def column(name: str) -> Array:
        return frame[name].cast(pl.Float64).to_numpy()

    def whole(name: str) -> npt.NDArray[np.int64]:
        return frame[name].cast(pl.Int64).to_numpy()

    pairs = list(zip(whole("Variant_Id").tolist(), whole("Regime_Id").tolist(), strict=True))
    schedules = {pair: schedule_for(tables, *pair, None) for pair in dict.fromkeys(pairs)}
    place = {pair: k for k, pair in enumerate(schedules)}
    scheme = np.array([place[pair] for pair in pairs])

    shares, fund_charge = _slots(frame)
    norm = shares / _total(shares)
    instalment, annual_premium = column("Instalment_Premium"), column("Annualised_Premium")
    payable, frequency = whole("Instalments_Payable"), whole("Premium_Frequency")
    paying_months = whole("Premium_Payment_Term") * 12
    single = column("V_single_premium") != 0
    interval = 12 // np.maximum(frequency, 1)
    rebalance = column("V_auto_rebalance") != 0
    loyal, loyalty_start = column("V_loyalty_on") != 0, column("V_loyalty_start_year")
    needs_all = column("V_loyalty_requires_full_premiums") != 0
    on_average = column("V_loyalty_basis") == 1
    guaranteed = column("V_guaranteed_addition_rate") * annual_premium
    escalation = [1 + value for value in column("V_admin_escalation").tolist()]

    # Policies with one cap and the same paying months share the growth of a unit of premium.
    patterns = np.stack(
        [scheme, single, np.where(single, 0, paying_months), np.where(single, 0, interval)]
    )
    _, first, pattern = np.unique(patterns, axis=1, return_index=True, return_inverse=True)

    terms = whole("Policy_Term")
    years = int(terms.max())
    month = np.arange(1, 12 * years + 1)
    due = np.where(
        single[:, None],
        month == 1,
        (month <= paying_months[:, None])
        & ((frequency == 12)[:, None] | (month % interval[:, None] == 1)),
    )
    year = np.arange(1, years + 1)
    paid = np.cumsum(due, axis=1)[:, 11::12]
    full = paid >= np.where(
        single[:, None], 1, np.minimum(year * frequency[:, None], payable[:, None])
    )
    rate = {
        name: np.array([[s.year(name, y) for y in year.tolist()] for s in schedules.values()])
        for name in RATES
    }
    scales = {value: [value**y for y in range(years)] for value in set(escalation)}

    # As `illustration.accumulate`: the premiums so far at the yield the cap leaves.
    wanted = np.full((frame.height, years), -np.inf)
    for k, one in enumerate(first):
        rows = np.flatnonzero(pattern == k)
        dates = np.flatnonzero(due[one]) / 12
        for y in range(max(FIRST_ADDITION_YEAR, FIRST_MEASUREMENT_YEAR), years + 1):
            target = 1.0 + float(gross.annual - rate["riy_cap"][scheme[one], y - 1])
            grown_by = target ** (y - dates[dates < y])
            wanted[rows, y - 1] = np.sum(instalment[rows, None] * grown_by, axis=1)

    result = np.zeros((frame.height, years))
    whole_book = (
        instalment,
        due,
        (~needs_all[:, None] | full) & loyal[:, None] & (year >= loyalty_start[:, None]),
        np.ascontiguousarray(norm.T),
        np.ascontiguousarray(fund_charge.T),
        rebalance,
        terms,
        rate["pac_rate"][scheme],
        rate["admin"][scheme] * np.array([scales[value] for value in escalation]),
        rate["loyalty_rate"][scheme],
        on_average,
        annual_premium,
        rate["booster_rate"][scheme],
        guaranteed,
        1 + gross.monthly,
        wanted,
        result,
    )
    roll = _compiled()

    def roll_part(first: int) -> None:
        roll(
            *(
                each[first : first + PART] if isinstance(each, np.ndarray) else each
                for each in whole_book
            )
        )

    # Each policy is its own, so the parts run side by side.
    with ThreadPoolExecutor(int(numba.get_num_threads())) as pool:  # type: ignore[no-untyped-call]
        list(pool.map(roll_part, range(0, frame.height, PART)))
    return result
