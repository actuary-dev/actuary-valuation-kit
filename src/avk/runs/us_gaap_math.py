"""Monthly gross flows, retrospective group measurement and locked-rate movements."""

from dataclasses import dataclass
from typing import NamedTuple

import numpy as np

from avk.runs.us_gaap_settings import BALANCES, STEPS
from avk.runs.us_reserve_math import Array, discounts
from avk.runtime.errors import InputError


class Flows(NamedTuple):
    premiums: Array
    advance: Array
    benefits: Array
    units: Array
    limited: Array
    start: Array
    end: Array
    costs: Array

    @classmethod
    def zeros(cls, months: int) -> "Flows":
        return cls(*np.zeros((8, months)))

    def combined(self, other: "Flows") -> "Flows":
        return Flows(*(a + b for a, b in zip(self, other, strict=True)))


@dataclass(frozen=True)
class History:
    benefits: float = 0
    premiums: float = 0
    limited: float = 0
    units: float = 0
    dac: float = 0


def remaining_dac(dac: float, actual: Flows, remaining: float) -> float:
    if not remaining:
        return 0.0
    service = np.cumsum(actual.units[::-1])[::-1] + remaining
    for units, cost, total in zip(actual.units, actual.costs, service, strict=True):
        dac = (dac + cost) * (1 - units / total)
    return dac


def accumulate(opening: History, actual: Flows, growth: float, dac: float) -> History:
    b, p, y, u = (
        opening.benefits,
        opening.premiums,
        opening.limited,
        opening.units,
    )
    for x, a, paid, _, limited, start, end, _ in zip(*actual, strict=True):
        b = (b + a) * growth + paid
        p = (p + x) * growth
        y = (y + limited) * growth
        u = (u + start) * growth + end
    return History(b, p, y, u, dac)


def measure(
    opening: History,
    actual: Flows,
    future: Flows,
    rate: float,
    current: Array,
    dac: float | None = None,
) -> dict[str, float]:
    """Both bases share one group ratio. Current is the monthly growth vector."""
    g = (1 + rate) ** (1 / 12)
    if dac is None:
        dac = remaining_dac(opening.dac, actual, float(future.units.sum()))
    history = accumulate(opening, actual, g, dac)
    start, end = discounts(np.stack((np.full_like(current, g), current)))
    pvp, market_p = (start * future.premiums).sum(axis=1)
    pvb, market_b = (start * future.advance + end * future.benefits).sum(axis=1)
    denominator = history.premiums + pvp
    ratio = min(1.0, (history.benefits + pvb) / denominator) if denominator else 1.0
    if ratio < 0:
        raise InputError("L0 implies negative net premiums. Supply reconciled AccB and AccP.")
    locked = max(0.0, pvb - ratio * pvp)
    market = max(0.0, market_b - ratio * market_p)
    lp = (start[0] * future.limited).sum()
    units = (start[0] * future.start + end[0] * future.end).sum()
    total = history.units + units
    release = (1 - ratio) * (history.limited + lp) / total if total else 0.0
    dpl = max(0.0, (1 - ratio) * history.limited - release * history.units) if units else 0.0
    values = dict(
        Locked_Rate=rate,
        AccB=history.benefits,
        AccP=history.premiums,
        AccLP=history.limited,
        AccU=history.units,
        PVB_Locked=pvb,
        PVP_Locked=pvp,
        PVB_Current=market_b,
        PVP_Current=market_p,
        Net_Premium_Ratio=ratio,
        LFPB_Locked=locked,
        LFPB_Current=market,
        AOCI=market - locked,
        PVLP=lp,
        PVU=units,
        Release_Rate=release,
        DPL=dpl,
        DAC=history.dac,
    )
    if not np.isfinite(list(values.values())).all():
        raise InputError("Check US_GAAP rates and amounts. A group value is not finite.")
    return values


def movement(
    opening: dict[str, float],
    revised: dict[str, float],
    actual: Flows,
    expected_units: Array,
    existing: dict[str, float],
    closing: dict[str, float],
) -> list[dict[str, float]]:
    """Take differences in cents so the published rows reconcile in decimal arithmetic."""
    p, z = revised["Net_Premium_Ratio"], revised["Release_Rate"]
    interest = (1 + revised["Locked_Rate"]) ** (1 / 12) - 1
    rows = []
    for name in BALANCES:
        initial = revised[name] if name != "DAC" else opening[name]
        parts = dict.fromkeys(STEPS, 0)
        parts["Opening"] = round(opening[name] * 100)
        parts["Assumptions"] = round(initial * 100) - parts["Opening"]
        parts["New_Business"] = round(closing[name] * 100) - round(existing[name] * 100)
        if name == "DAC":
            parts["Deferrable"] = round(actual.costs.sum() * 100)
            months = len(actual.units)
            units = np.pad(expected_units, (0, max(0, months - len(expected_units))))
            schedule = actual._replace(units=units[:months])
            expected = remaining_dac(initial, schedule, float(units[months:].sum()))
            parts["Amortisation"] = round(expected * 100) - parts["Opening"] - parts["Deferrable"]
        else:
            if name == "DPL":
                added, start, end = (1 - p) * actual.limited, z * actual.start, z * actual.end
                outgo = "Release"
            else:
                added, start, end = p * actual.premiums, actual.advance, actual.benefits
                outgo = "Benefits"
            balance, earned = initial, 0.0
            for premium, advance, paid in zip(added, start, end, strict=True):
                balance += premium - advance
                earned += balance * interest
                balance += balance * interest - paid
            parts["Interest"] = round(earned * 100)
            parts["Net_Premiums"] = round(added.sum() * 100)
            parts[outgo] = -round((start + end).sum() * 100)
        locked = round(closing[name] * 100)
        parts["Experience"] = locked - sum(parts.values())
        parts["Closing_Locked"] = locked
        parts["Closing_Current"] = (
            round(closing["LFPB_Current"] * 100) if name == "LFPB_Locked" else locked
        )
        parts["Discount_Rate"] = parts["Closing_Current"] - locked
        rows.append({k: v / 100 for k, v in parts.items()})
    return rows
