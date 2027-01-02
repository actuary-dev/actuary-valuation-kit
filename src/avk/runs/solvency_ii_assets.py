"""The assets a person supplies to a Solvency II run, and what each market change does to them.

Section 4 of docs/solvency-ii.md gives the columns and the formulas.
"""

import csv
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np

from avk.model.measures.stress import Array
from avk.runs.numbers import finite_number
from avk.runs.solvency_ii_curve import monthly_forwards
from avk.runtime.errors import ConfigError
from avk.runtime.progress import fingerprint

BONDS = ("government_bond", "bond")
CLASSES = ("cash", *BONDS, "equity_type_1", "equity_type_2")
RATED = ("cash", "bond")
BOND_COLUMNS = ("nominal", "coupon", "payments_per_year", "maturity")
COLUMNS = ("asset", "class", "market_value", "credit_quality_step", *BOND_COLUMNS)
STEPS = range(7)
# Delegated Regulation 176(3) and, without a rating, 176(4): the fall in value at the start of each
# band of modified duration, and for each further year. The bands start at 0, 5, 10, 15 and 20.
SPREAD: dict[int | None, tuple[tuple[float, float], ...]] = {
    0: ((0, 0.009), (0.045, 0.005), (0.070, 0.005), (0.095, 0.005), (0.120, 0.005)),
    1: ((0, 0.011), (0.055, 0.006), (0.085, 0.005), (0.110, 0.005), (0.135, 0.005)),
    2: ((0, 0.014), (0.070, 0.007), (0.105, 0.005), (0.130, 0.005), (0.155, 0.005)),
    3: ((0, 0.025), (0.125, 0.015), (0.200, 0.010), (0.250, 0.010), (0.300, 0.005)),
    4: ((0, 0.045), (0.225, 0.025), (0.350, 0.018), (0.440, 0.005), (0.466, 0.005)),
    5: ((0, 0.075), (0.375, 0.042), (0.585, 0.005), (0.610, 0.005), (0.635, 0.005)),
    None: ((0, 0.030), (0.150, 0.017), (0.235, 0.012), (0.295, 0.012), (0.355, 0.005)),
}
SPREAD[6] = SPREAD[5]
# Delegated Regulation 199(2) and, for a bank without a rating, 199(7).
DEFAULT_PROBABILITY: dict[int | None, float] = {
    0: 0.00002,
    1: 0.0001,
    2: 0.0005,
    3: 0.0024,
    4: 0.012,
    5: 0.042,
    6: 0.042,
    None: 0.005,
}


@dataclass(frozen=True)
class Asset:
    """One holding. `months` and `payments` are a bond's payments after the valuation date."""

    name: str
    kind: str
    value: float
    step: int | None = None
    months: Array | None = None
    payments: Array | None = None

    def duration(self) -> float:
        """The modified duration in years at the bond's own yield."""
        assert self.months is not None and self.payments is not None
        years = self.months / 12
        yearly = _constant_rate(self.payments, years, self.value)
        worth = self.payments * np.exp(-yearly * years)
        return float((years * worth).sum() / self.value / np.exp(yearly))

    def spread_loss(self) -> float:
        if self.kind != "bond":
            return 0.0
        return self.value * spread_fall(self.duration(), self.step)

    def interest_loss(self, basic: Array, scenario: Array) -> float:
        """The fall in value when the risk-free curve becomes `scenario` and the spread stays."""
        if self.kind not in BONDS:
            return 0.0
        assert self.months is not None and self.payments is not None
        now, then = (self.payments * _discounts(curve, self.months) for curve in (basic, scenario))
        margin = np.exp(-_constant_rate(now, self.months / 12, self.value) * self.months / 12)
        return self.value - float((then * margin).sum())


def spread_fall(duration: float, step: int | None) -> float:
    """The share of its value that a bond loses."""
    years = max(duration, 1.0)
    band = min(int(np.ceil(years / 5)) - 1, 4)
    start, slope = SPREAD[step][band]
    return min(start + slope * (years - 5 * band), 1.0)


def _discounts(spots: Array, months: Array) -> Array:
    factors = np.cumprod(1 / (1 + monthly_forwards(spots, 12 * len(spots) + 1)))
    result: Array = factors[months.astype(int)]
    return result


def _constant_rate(payments: Array, years: Array, value: float) -> float:
    """The constant rate, continuously compounded, at which the payments are worth `value`.

    The logarithm of their worth is a falling, convex function of the rate, so Newton's method
    reaches the root from any start."""
    rate = 0.0
    for _ in range(100):
        worth = payments * np.exp(-rate * years)
        total = float(worth.sum())
        step = float(np.log(total / value)) * total / float((years * worth).sum())
        rate += step
        if abs(step) < 1e-15:
            break
    return rate


def read_assets(path: Path, valuation_date: date, years: int) -> tuple[Asset, ...]:
    """The holdings in the file, each checked. `years` is the length of the curve."""

    def refuse(reason: str) -> ConfigError:
        return ConfigError(f"Solvency_II.Capital.Assets, {path.name}: {reason}")

    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            if reader.fieldnames is None or set(reader.fieldnames) != set(COLUMNS):
                raise refuse(f"use the columns {', '.join(COLUMNS)}")
            rows = list(reader)
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise refuse(f"cannot read the file: {exc}") from exc
    fingerprint(path)
    assets = []
    for number, row in enumerate(rows, 2):
        try:
            assets.append(_asset(row, valuation_date, years))
        except (ConfigError, ValueError) as exc:
            raise refuse(f"line {number}: {exc}") from exc
    names = [asset.name for asset in assets]
    if len(set(names)) < len(names):
        raise refuse("give every asset a name of its own, and all cash at one bank one row")
    return tuple(assets)


def _asset(row: dict[str, str], valuation_date: date, years: int) -> Asset:
    if any(value is None for value in row.values()) or None in row:
        raise ConfigError("write one value for each column, and leave out nothing but the text")
    row = {name: value.strip() for name, value in row.items()}
    name, kind = row["asset"], row["class"]
    if not name or kind not in CLASSES:
        raise ConfigError(f"asset needs a name, and class one of {', '.join(CLASSES)}")
    unused = [
        column
        for column in ("credit_quality_step", *BOND_COLUMNS)
        if row[column] and kind not in (RATED if column == "credit_quality_step" else BONDS)
    ]
    if unused:
        raise ConfigError(f"leave {', '.join(unused)} empty for the class {kind}")
    value = finite_number(row["market_value"], "market_value")
    if value < 0 or (value == 0 and kind in BONDS):
        raise ConfigError("market_value must be positive")
    step = None
    if row["credit_quality_step"]:
        if row["credit_quality_step"] not in map(str, STEPS):
            raise ConfigError("credit_quality_step is 0 to 6, or empty without a rating")
        step = int(row["credit_quality_step"])
    if kind not in BONDS:
        return Asset(name, kind, value, step)
    nominal, coupon = (finite_number(row[c], c) for c in ("nominal", "coupon"))
    if nominal <= 0 or coupon < 0:
        raise ConfigError("nominal must be positive and coupon must not be negative")
    if row["payments_per_year"] not in ("1", "2", "4", "12"):
        raise ConfigError("payments_per_year is 1, 2, 4 or 12")
    maturity = date.fromisoformat(row["maturity"])
    whole = 12 * (maturity.year - valuation_date.year) + maturity.month - valuation_date.month
    last = whole + (_day(maturity) > _day(valuation_date))
    if not 0 < last <= 12 * years:
        raise ConfigError(f"maturity must be after the valuation date and within {years} years")
    gap = 12 // int(row["payments_per_year"])
    months = np.arange(last, 0, -gap, dtype=np.float64)[::-1]
    payments = np.full(len(months), nominal * coupon * gap / 12)
    payments[-1] += nominal
    return Asset(name, kind, value, step, months, payments)


def _day(day: date) -> int:
    """The day of the month, with every month end alike."""
    from calendar import monthrange

    return 31 if day.day == monthrange(day.year, day.month)[1] else day.day


def losses(assets: Sequence[Asset], basic: Array, up: Array, down: Array) -> dict[str, float]:
    """The fall in the value of all assets under each market change, but for share prices."""
    return {
        "interest_up": sum(asset.interest_loss(basic, up) for asset in assets),
        "interest_down": sum(asset.interest_loss(basic, down) for asset in assets),
        "spread": sum(asset.spread_loss() for asset in assets),
    }


def held(assets: Sequence[Asset], kind: str) -> float:
    return float(sum(asset.value for asset in assets if asset.kind == kind))
