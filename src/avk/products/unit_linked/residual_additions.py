"""Residual additions of a whole book: `illustration.project` on columns.

`project(case, gross, risk_charges=False, residual=True)` rolls one life at a time. Here each
array holds one value per policy (and one row per fund slot), and every step repeats the
scalar roll's operations in the same order, so the additions have the same bits.
"""

from collections.abc import Mapping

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
RATES = ("pac_rate", "admin", "loyalty_rate", "booster_rate", "riy_cap")


def _total(slots: Array) -> Array:
    """The sum over fund slots with the rounding of Python's `sum`, which carries the error
    of each addition and adds it at the end."""
    high = slots[0]
    low = np.zeros_like(high)
    for value in slots[1:]:
        added = high + value
        larger = np.abs(high) >= np.abs(value)
        low = low + np.where(larger, (high - added) + value, (value - added) + high)
        high = added
    result: Array = np.where(np.isfinite(low), high + low, high)
    return result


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
    growth = 1 + gross.monthly

    # Policies with one cap and the same paying months share the growth of a unit of premium.
    patterns = np.stack(
        [scheme, single, np.where(single, 0, paying_months), np.where(single, 0, interval)]
    )
    _, pattern = np.unique(patterns, axis=1, return_inverse=True)
    members = [np.flatnonzero(pattern == k) for k in range(int(pattern.max()) + 1)]
    times: list[list[float]] = [[] for _ in members]

    terms = whole("Policy_Term")
    years = int(terms.max())
    result = np.zeros((frame.height, years))
    funds = np.zeros_like(shares)
    total = np.zeros(frame.height)
    year_sum = np.zeros(frame.height)
    paid = np.zeros(frame.height, dtype=np.int64)
    for year in range(1, years + 1):
        rate = {
            name: np.array([s.year(name, year) for s in schedules.values()])[scheme]
            for name in RATES
        }
        scales = {value: value ** (year - 1) for value in set(escalation)}
        admin = rate["admin"] * np.array([scales[value] for value in escalation])
        for month in range(12 * year - 11, 12 * year + 1):
            due = np.where(
                single,
                month == 1,
                (month <= paying_months) & ((frequency == 12) | (month % interval == 1)),
            )
            for k, rows in enumerate(members):
                if due[rows[0]]:
                    times[k].append((month - 1) / 12)
            paid += due
            premium = instalment * due
            opening = funds
            if month % 12 == 1 and month > 1:
                opening = np.where(rebalance, total * norm, funds)
            before = opening + (premium - premium * rate["pac_rate"]) * norm
            base = _total(before)
            covered = (base > admin) & (base > 0)
            keep = np.where(covered, 1.0 - admin / np.where(covered, base, 1.0), 0.0)
            after = before * keep
            if month % 12:
                grown = after * growth
                funds = grown - grown * fund_charge
                total = _total(funds)
                year_sum = year_sum + total
                continue
            left = _total(after)
            average = (year_sum + left) / 12
            full = paid >= np.where(single, 1, np.minimum(year * frequency, payable))
            loyalty = np.where(
                loyal & (year >= loyalty_start) & (~needs_all | full),
                rate["loyalty_rate"] * np.where(on_average, average, annual_premium),
                0.0,
            )
            additions = loyalty + rate["booster_rate"] * average + guaranteed
            share = np.where(left > 0, after / np.where(left > 0, left, 1.0), norm)
            grown = (after + additions * share) * growth
            funds = grown - grown * fund_charge
            total = _total(funds)
            if year >= max(FIRST_ADDITION_YEAR, FIRST_MEASUREMENT_YEAR):
                target = gross.annual - rate["riy_cap"]
                wanted = np.zeros(frame.height)
                for rows, dates in zip(members, times, strict=True):
                    # As `illustration.accumulate`: the premiums so far at the target rate.
                    grown_by = (1.0 + float(target[rows[0]])) ** (year - np.asarray(dates))
                    wanted[rows] = np.sum(instalment[rows, None] * grown_by, axis=1)
                added = np.maximum(wanted - total, 0.0)
                credited = added > 0
                funds = np.where(credited, funds + added * norm, funds)
                total = np.where(credited, _total(funds), total)
                result[:, year - 1] = added
            year_sum = np.zeros(frame.height)
    result[np.arange(1, years + 1) > terms[:, None]] = 0.0
    return result
