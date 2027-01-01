"""Health underwriting and diversification from sections 3 and 4 of the method."""

from dataclasses import replace
from math import hypot, sqrt

import numpy as np
import second_calculation as second
import second_capital as cap
from projected import EVERY, Projection, changes

from avk.model.measures.stress import Array

MASS_ACCIDENT_WEIGHTS = {
    "ACCIDENTAL_DEATH_RIDER": 0.10,
    "DISABILITY_RIDER": 0.035,
    "CRITICAL_ILLNESS_RIDER": 0.0,
}


def claimants_remaining_value(book: Projection, month: int) -> Array:
    """Value the future cost of the claimants already in payment at this month end."""
    grid = book.base
    value = np.zeros(book.policies)
    if "claim_stock" not in grid:
        return value

    stock = grid["claim_stock"][:, month].copy()
    duration = book.points["Duration_in_Months"].to_numpy()
    term = 12 * book.points["Policy_Term"].to_numpy()
    discount = 1.0
    for t in range(month + 1, book.months):
        end_discount = discount / (1 + book.rates[t])
        # Waiver is paid at month end on opening stock. Maintenance uses closing stock
        # but is valued at the start of the month, like the rest of expense outgo.
        value += stock * grid["base_premium_due"][:, t] * end_discount
        stock *= (1 - grid["q"][:, t]) * (duration + t <= term)
        covered = grid["lives_begin"][:, t] + grid["claim_stock"][:, t]
        expense_each = np.divide(
            grid["expense_outgo"][:, t], covered, out=np.zeros_like(stock), where=covered > 0
        )
        value += stock * expense_each * discount
        discount = end_discount
    return value


def rider_losses(book: Projection, year: int, *, life_catastrophe: bool = False):
    """Net and gross losses, projecting with unchanged experience through the year end."""
    month = 12 * year
    before = book.values(book.base, month)
    net, gross = {}, {}
    ones = [1.0] * book.policies
    for name, case in changes(book.product, book.months).items():
        if name == "catastrophe" and not life_catastrophe:
            continue
        shocks = {}
        for risk, shock in case.shocks.items():
            if shock.windows:
                windows = tuple(
                    replace(w, start=w.start + month, end=min(w.end + month, book.months - 1))
                    for w in shock.windows
                    if w.start + month < book.months
                )
                shocks[risk] = replace(shock, windows=windows)
            else:
                start = month + (shock.start if shock.start is not None else 1)
                end = (
                    book.months - 1
                    if shock.end is None
                    else min(month + shock.end, book.months - 1)
                )
                shocks[risk] = replace(shock, start=start, end=end)
        after = book.values(book.grid(replace(case, shocks=shocks)), month)
        net[name] = second.policy_capital(ones, before, after, name in EVERY)
        gross[name] = second.policy_capital(
            ones, [(g, g) for g, _ in before], [(g, g) for g, _ in after], name in EVERY
        )
    in_force = (book.base["lives_end"][:, month] > 0).tolist()
    remaining = claimants_remaining_value(book, month).tolist()
    for losses, values in ((net, before), (gross, [(g, g) for g, _ in before])):
        losses["mass"] = second.mass_lapse(in_force, values, remaining, 0.4)
        losses["revision"] = 0.0
        losses.setdefault("disability", 0.0)
    return net, gross


def catastrophes(product: str, exposure: float, accident_ratio: float):
    accident = accident_ratio * MASS_ACCIDENT_WEIGHTS[product] * exposure
    pandemic = 0.000075 * exposure if product == "DISABILITY_RIDER" else 0.0
    return accident, pandemic


def health_capital(losses, accident: float, pandemic: float):
    lapse = max(losses[name] for name in ("up", "down", "mass"))
    risks = {name: losses[name] for name in ("mortality", "longevity", "disability", "expenses")}
    slt = second.life_capital({**risks, "revision": 0.0, "lapse": lapse, "catastrophe": 0.0})
    catastrophe = hypot(accident, pandemic)
    return lapse, slt, catastrophe, sqrt(slt**2 + catastrophe**2 + 0.5 * slt * catastrophe)


def underwriting(life: float, health: float) -> float:
    return sqrt(life**2 + health**2 + 0.5 * life * health)


def basic_requirement(market: float, default: float, life: float, health: float) -> float:
    return sqrt(
        cap.bscr(market, default, life) ** 2 + health**2 + 0.5 * health * (market + default + life)
    )
