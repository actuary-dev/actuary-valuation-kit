"""Monthly gross flows, retrospective group measurement and locked-rate movements."""

from dataclasses import dataclass
from typing import NamedTuple

import numpy as np

from avk.runs.us_gaap_settings import ACCOUNT_STEPS, BALANCES, STEPS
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


@dataclass(frozen=True)
class AccountMonth:
    growth: float = 1
    charges: float = 0
    end_assessments: float = 0
    excess: float = 0
    deposits: float = 0
    credit: float = 0
    exits: float = 0


class AccountFuture(NamedTuple):
    units: Array
    balance: float
    pve: float
    pva: float


def measure_account(
    opening: dict[str, float],
    months: list[AccountMonth],
    future: AccountFuture,
    dac: float,
    sales: list[AccountMonth] | None = None,
) -> dict[str, float]:
    values = dict(Account_Balance=future.balance)
    if "AccE" in opening:
        e, a = opening["AccE"], opening["AccA"]
        for i, old in enumerate(months):
            new = sales[i] if sales else AccountMonth()
            e = e * old.growth + old.excess + new.excess
            a = (
                (a + old.charges + new.charges) * old.growth
                + old.end_assessments
                + new.end_assessments
            )
        total = a + future.pva
        settled = not (future.pve or future.pva or future.units.any())
        ratio = 0.0
        if not settled:
            if total < 0 or (total == 0 and e + future.pve):
                raise InputError(
                    "Zero total assessments with benefits or negative assessments. "
                    "Check AccA and charges. Resolve the treatment before reporting."
                )
            if total:
                ratio = (e + future.pve) / total
        values.update(
            AccE=e,
            AccA=a,
            PVE=future.pve,
            PVA=future.pva,
            Benefit_Ratio=ratio,
            Additional_Liability=max(0.0, ratio * a - e) if future.pve or future.pva else 0.0,
        )
    values["DAC"] = dac
    if not np.isfinite(list(values.values())).all():
        raise InputError("Check US_GAAP rates and amounts. A group value is not finite.")
    return values


def remaining_dac(dac: float, actual: Flows, remaining: float) -> float:
    if not remaining:
        return 0.0
    service = np.cumsum(actual.units[::-1])[::-1] + remaining
    for units, cost, total in zip(actual.units, actual.costs, service, strict=True):
        dac = (dac + cost) * (1 - units / total)
    return dac


def closing_dac(
    dac: float, actual: Flows, held: Array, expected: Array | None
) -> tuple[float, float, float]:
    """Return the cost kept, the cost on the opening projection and the excess exit write-off."""
    pooled = remaining_dac(dac, actual, float(held.sum()))
    if expected is None:
        return pooled, 0.0, 0.0
    months = len(actual.units)
    scheduled = remaining_dac(
        dac, actual._replace(units=expected[:months]), float(expected[months:].sum())
    )
    if months >= len(expected) or held[0] >= expected[months]:
        return pooled, scheduled, 0.0
    kept = scheduled * held[0] / expected[months]
    return kept, scheduled, scheduled - kept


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
    dac: float,
) -> dict[str, float]:
    """Both bases share one group ratio. Current is the monthly growth vector."""
    g = (1 + rate) ** (1 / 12)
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
    scheduled: float,
    write_off: float,
    existing: dict[str, float],
    closing: dict[str, float],
    ledger: list[AccountMonth] | None = None,
    balances: tuple[str, ...] = BALANCES,
) -> list[dict[str, float]]:
    """Take differences in cents so the published rows reconcile in decimal arithmetic."""
    rows = []
    for name in balances:
        initial = revised[name] if name != "DAC" else opening[name]
        parts = dict.fromkeys(
            STEPS if ledger is None else (*STEPS[:-3], *ACCOUNT_STEPS, *STEPS[-3:]), 0
        )
        parts["Opening"] = round(opening[name] * 100)
        parts["Assumptions"] = round(initial * 100) - parts["Opening"]
        parts["New_Business"] = round(closing[name] * 100) - round(existing[name] * 100)
        if name == "DAC":
            parts["Deferrable"] = round(actual.costs.sum() * 100)
            parts["Amortisation"] = round(scheduled * 100) - parts["Opening"] - parts["Deferrable"]
            parts["Exit_Write_Off"] = -round(write_off * 100)
        elif name == "Account_Balance":
            assert ledger is not None
            parts["Deposits"] = round(sum(m.deposits for m in ledger) * 100)
            parts["Charges"] = -round(sum(m.charges for m in ledger) * 100)
            parts["Interest"] = round(sum(m.credit for m in ledger) * 100)
            parts["Account_Exits"] = -round(sum(m.exits for m in ledger) * 100)
        elif name == "Additional_Liability":
            assert ledger is not None
            ratio = revised["Benefit_Ratio"]
            balance, earned, added_total = initial, 0.0, 0.0
            for m in ledger:
                balance += ratio * m.charges
                earned += balance * (m.growth - 1)
                balance = balance * m.growth + ratio * m.end_assessments - m.excess
                added_total += ratio * (m.charges + m.end_assessments)
            parts["Assessments"] = round(added_total * 100)
            parts["Interest"] = round(earned * 100)
            parts["Benefits"] = -round(sum(m.excess for m in ledger) * 100)
        else:
            p, z = revised["Net_Premium_Ratio"], revised["Release_Rate"]
            interest = (1 + revised["Locked_Rate"]) ** (1 / 12) - 1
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
