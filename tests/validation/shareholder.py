"""Profit, tax, solvency capital and the value to the shareholder of one term policy.

Plain Python, written from the description of each figure. It shares no code with the engine.
"""

from . import term
from .term import Columns, Policy, Shocks, Tables

FLOOR = "reinsurance_credit_floor"


def _share(net: float, gross: float, floor: float) -> float:
    """How much of the gross amount still counts after reinsurance."""
    return min(max(net / gross, floor), 1.0) if gross else 1.0


def _ahead(premiums: list[float], rates: list[float]) -> list[float]:
    """Value at the end of each month of the later premiums, each paid as its month opens."""
    out = [0.0] * len(premiums)
    for t in range(len(premiums) - 1, 0, -1):
        out[t - 1] = premiums[t] + out[t] / (1 + rates[t])
    return out


def capital(p: Policy, tables: Tables, best: Columns, prudent: Columns) -> Columns:
    """The reserve held for the lives expected to be there, and the capital it asks for."""
    of_reserve = tables.parameter("reserve_capital_factor")
    of_risk = tables.parameter("sum_at_risk_capital_factor")
    reserve_floor = tables.parameter(f"reserve_{FLOOR}")
    risk_floor = tables.parameter(f"sum_at_risk_{FLOOR}")
    target = tables.parameter("target_capital_ratio")
    names = ("reserve", "gross_risk", "net_risk", "reserve_part", "risk_part", "capital")
    v: Columns = {name: [] for name in names}
    for t in range(len(best["end"])):
        lives = best["end"][t]
        # Nothing is held at the valuation date: month 1 sets up the whole reserve and capital.
        held = prudent["net_reserve"][t] * (lives + best["maturities"][t]) if t else 0.0
        gross = max(p.cover * lives - held, 0.0)
        net = max((p.cover - best["ceded_cover"][t]) * lives - held, 0.0)
        kept = _share(prudent["net_reserve"][t], prudent["gross_reserve"][t], reserve_floor)
        first = held * of_reserve * kept * target
        second = gross * of_risk * _share(net, gross, risk_floor) * target
        if p.duration + t >= p.months:
            second = 0.0
        row = (held, gross, net, first, second, max(first + second, 0.0) if t else 0.0)
        for name, value in zip(names, row, strict=True):
            v[name].append(value)
    return v


def signature(best: Columns, v: Columns, rates: list[float], tables: Tables) -> Columns:
    """Month by month at one rate of interest: profit, transfer, tax and the cost of capital."""
    tax, transfer = tables.parameter("Tax Rate"), tables.parameter("profit_transfer_rate")
    outgo = term._outgo(best, rates, best["ri_premiums"])
    names = (
        "interest", "income", "reserve_up", "reserve_interest", "gross_profit", "transfer", "tax",
        "profit", "capital_up", "capital_interest", "capital_cost",
    )  # fmt: skip
    out: Columns = {name: [0.0] for name in names}
    for t in range(1, len(rates)):
        opening = sum(
            sign * best[name][t]
            for sign, name in (
                (1, "premiums"), (-1, "commission"), (-1, "initial"), (-1, "renewal"),
                (-1, "ri_premiums"),
            )
        )  # fmt: skip
        income = best["ri_recoveries"][t] - best["ri_premiums"][t] - outgo[t]
        up = v["reserve"][t] - v["reserve"][t - 1]
        earned = v["reserve"][t - 1] * rates[t]
        before = income - up + earned
        moved = before * transfer
        taxed = (before - moved) * tax
        capital_up = v["capital"][t] - v["capital"][t - 1]
        capital_interest = v["capital"][t - 1] * rates[t]
        row = (
            opening * rates[t], income, up, earned, before, moved, taxed, before - moved - taxed,
            capital_up, capital_interest, capital_up - capital_interest * (1 - tax - transfer),
        )  # fmt: skip
        for name, value in zip(names, row, strict=True):
            out[name].append(value)
    return out


def value(p: Policy, tables: Tables, months: int, shocks: Shocks) -> tuple[Columns, Columns]:
    """The published best-estimate columns: at the expected return, and at the market curve."""
    prudent = term.reserves(p, tables, months, shocks)
    best = term.project(p, tables, months, shocks)
    v = capital(p, tables, best, prudent)
    usual = term.curve(tables, "interest_rates", "roi", months)
    market = term.curve(tables, "interest_rates", "reference_forward_rates", months)
    book = v | signature(best, v, usual, tables)
    mc = signature(best, v, market, tables)
    # Capital is discounted on the IFRS 17 curve, counted from the policy's own first month.
    name, column = "ifrs17_interest_rates", "if17_reference_forward_rates"
    own = [
        term.growth(tables.by_year(name, (p.duration + t - 1) // 12 + 1, column))
        if t and p.duration + t > 0
        else 0.0
        for t in range(months)
    ]
    started = [p.duration + t >= 0 for t in range(months)]
    for figure, flows in (
        ("future_profit", term.later(mc["profit"], market)),
        ("future_premium", _ahead(best["premiums"], market)),
        ("best_estimate", term.later(mc["income"], market)),
        ("friction", term.later(mc["capital_cost"], own)),
    ):
        mc[figure] = [x if on else 0.0 for x, on in zip(flows, started, strict=True)]
    return book, mc
