"""The capital of a whole Solvency II run, from each product's losses and exposures.

Section 4 of docs/solvency-ii.md, and the capital of article 38 that the risk margin runs off.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

from avk.model.measures.stress import Array
from avk.products.registry import made_from
from avk.runs.solvency_ii_assets import DEFAULT_PROBABILITY, Asset, held, losses
from avk.runs.solvency_ii_capital import (
    EQUITY_TYPE_1,
    EQUITY_TYPE_2,
    MCR_FLOOR_EUR,
    after_bonuses,
    basic_requirement,
    bonus_relief,
    default,
    equity,
    market,
    minimum_requirement,
    operational,
    reinsurer_loss,
)
from avk.runs.solvency_ii_curve import Curve
from avk.runs.solvency_ii_health import health_capital
from avk.runs.solvency_ii_life import LOSSES, RunOff, life_capital
from avk.runs.solvency_ii_risk_margin import risk_margin
from avk.runs.solvency_ii_settings import CapitalSettings, PastYears, RuleVersion

LINKED, PARTICIPATING = "UNIT_LINKED", "PARTICIPATING"
MARKET = ("interest_up", "interest_down", "equity_type_1")


@dataclass(frozen=True)
class Market:
    """The rise in each product's net best estimate under each market change, today."""

    liabilities: Mapping[str, Mapping[str, float]]
    assets: Sequence[Asset] = field(default=())


def requirement(
    parts: Mapping[str, RunOff],
    asked: CapitalSettings,
    version: RuleVersion,
    probability: float | None,
    *,
    curve: Curve | None = None,
    today: Market | None = None,
) -> dict[str, Array]:
    """The capital at each year end. With `today`, which is one year end, market risk and the
    relief from deferred tax take part; without it, this is the capital of article 38."""
    first = next(iter(parts.values()))
    years = len(first.exposures["best_estimate"])
    nil = np.zeros(years)
    exposure = {
        name: _sum([part.exposures[name] for part in parts.values()], years)
        for name in first.exposures
    }
    shared = _made_from(PARTICIPATING, parts, years)
    named = asked.health.products if asked.health else ()
    lives = [part for code, part in parts.items() if code not in named]
    whole = {risk: _sum([part.net[risk] for part in lives], years) for risk in LOSSES}
    before = {risk: _sum([part.gross[risk] for part in lives], years) for risk in LOSSES}
    cut, bonuses = asked.bonus_cut, exposure["bonuses"]
    after = {risk: after_bonuses(whole[risk], shared.net[risk], cut, bonuses) for risk in LOSSES}
    uninsured = {
        risk: after_bonuses(before[risk], shared.gross[risk], cut, bonuses) for risk in LOSSES
    }

    life = life_capital(whole, after)
    health = health_capital(parts, asked.health)
    health_risk = health.get("health", nil)
    items = life | health
    market_risk = market_after = nil
    banks: list[tuple[Array, float]] = []
    if today is not None:
        assert curve is not None
        found = _market(today, asked, version, curve, float(bonuses[0]))
        market_after = np.array([found.pop("market_after")])
        items |= {name: np.array([amount]) for name, amount in found.items()}
        market_risk = items["market"]
        banks = [
            (np.array([asset.value]), DEFAULT_PROBABILITY[asset.step])
            for asset in today.assets
            if asset.kind == "cash"
        ]
    without = health_capital(parts, asked.health, gross=True).get("health", nil)
    lost = reinsurer_loss(
        exposure["recoverable"],
        basic_requirement(nil, nil, life_capital(before, uninsured)["life"], without),
        basic_requirement(nil, nil, life["life"], health_risk),
    )
    reinsurer = [(lost, probability)] if probability else []  # 0 is a wish for no adjustment
    default_risk = default([*reinsurer, *banks], years)
    basic = basic_requirement(market_risk, default_risk, life["life"], health_risk)
    net_basic = basic_requirement(
        market_after, default_risk, life_capital(after)["life"], health_risk
    )
    relief = bonus_relief(basic, net_basic, bonuses)
    charge = operational(basic, *_past(parts, exposure, asked.past))
    items |= {
        "default": default_risk,
        "basic_requirement": basic,
        "relief_from_bonuses": -relief,
        "operational": charge,
    }
    required = np.where(exposure["policies"] > 0, basic - relief + charge, 0.0)
    if today is not None:
        limit = asked.net_deferred_tax_liability + asked.supported_tax_relief
        tax = np.minimum(asked.tax_rate * required, limit)
        items["relief_from_deferred_tax"] = -tax
        required = required - tax
    return {**items, "requirement": required}


def shared_margin(
    parts: Mapping[str, RunOff],
    asked: CapitalSettings,
    version: RuleVersion,
    probability: float | None,
    basic: Array,
) -> tuple[Array, dict[str, float]]:
    """The run's capital at each year end, and its risk margin shared among the products in
    proportion to the margin of each alone. There, each has the premiums and expenses of its own
    projection, because those of the past are given for the whole business."""

    def capital(some: Mapping[str, RunOff], asked: CapitalSettings) -> Array:
        return requirement(some, asked, version, probability)["requirement"]

    whole = capital(parts, asked)
    own = asked.model_copy(update={"past": None})
    margin = risk_margin(whole, basic, version)
    alone = {
        code: risk_margin(capital({code: part}, own), basic, version)
        for code, part in parts.items()
    }
    total = sum(alone.values())
    return whole, {code: margin * part / total if total else 0.0 for code, part in alone.items()}


def _made_from(product: str, parts: Mapping[str, RunOff], years: int) -> RunOff:
    """The built-in product together with every product that a user made from it."""
    own = [part for code, part in parts.items() if made_from(code) == product]
    total = RunOff.nil(years)
    for sums, name in ((total.net, "net"), (total.gross, "gross"), (total.exposures, "exposures")):
        for key in sums:
            sums[key] = _sum([getattr(part, name)[key] for part in own], years)
    return total


def _sum(parts: Sequence[Array], years: int) -> Array:
    result: Array = np.sum([np.zeros(years), *parts], axis=0)
    return result


def _market(
    today: Market, asked: CapitalSettings, version: RuleVersion, curve: Curve, bonuses: float
) -> dict[str, float]:
    """Interest, equity and spread on the liabilities and on the assets."""
    assert curve.up is not None and curve.down is not None
    assets = losses(today.assets, curve.basic, curve.up, curve.down)
    share = asked.symmetric_adjustment or 0.0
    whole, after = {}, {}
    for change in MARKET:
        amounts = {code: part.get(change, 0.0) for code, part in today.liabilities.items()}
        whole[change] = sum(amounts.values()) + assets.get(change, 0.0)
        shared = sum(amount for code, amount in amounts.items() if made_from(code) == PARTICIPATING)
        passed = asked.bonus_cut * max(shared, 0.0)
        after[change] = whole[change] - min(passed, bonuses)
    falling = after["interest_down"] > after["interest_up"]
    worse = "interest_down" if falling else "interest_up"
    interest, interest_after = max(whole[worse], 0.0), max(after[worse], 0.0)
    type_1 = max(
        whole["equity_type_1"] + (EQUITY_TYPE_1 + share) * held(today.assets, "equity_type_1"), 0.0
    )
    type_2 = (EQUITY_TYPE_2 + share) * held(today.assets, "equity_type_2")
    shares, spread = equity(type_1, type_2), assets["spread"]

    def module(rates: float) -> float:
        return market(rates, shares, spread, falling=falling, version=version)

    return {
        "interest_up": max(whole["interest_up"], 0.0),
        "interest_down": max(whole["interest_down"], 0.0),
        "interest": interest,
        "equity_type_1": type_1,
        "equity_type_2": type_2,
        "equity": shares,
        "spread": spread,
        "market": module(interest),
        "market_after": module(interest_after),
    }


def _past(
    parts: Mapping[str, RunOff], exposure: Mapping[str, Array], given: PastYears | None
) -> tuple[Array, ...]:
    """The amounts of article 204, for the year up to each year end and the year before it. What
    the run file does not give is taken from the first year of the projection."""
    linked = _made_from(LINKED, parts, len(exposure["premiums"])).exposures
    premiums, linked_premiums = exposure["premiums"].copy(), linked["premiums"].copy()
    expenses = exposure["linked_expenses"].copy()
    if given is not None:
        premiums[0], linked_premiums[0] = given.premiums, given.linked_premiums
        expenses[0] = given.linked_expenses
    before, linked_before = (np.append(p[0], p[:-1]) for p in (premiums, linked_premiums))
    if given is not None:
        before[0], linked_before[0] = given.premiums_before, given.linked_premiums_before
    return (
        premiums,
        linked_premiums,
        before,
        linked_before,
        exposure["best_estimate"],
        linked["best_estimate"],
        expenses,
    )


def minimum(
    parts: Mapping[str, RunOff],
    net: Mapping[str, float],
    asked: CapitalSettings,
    currency: str,
    required: float,
) -> dict[str, float]:
    """The Minimum Capital Requirement from each product's net best estimate."""
    bonuses = sum(float(part.exposures["bonuses"][0]) for part in parts.values())
    amounts = {LINKED: 0.0, PARTICIPATING: 0.0, "other": 0.0}
    for code, amount in net.items():
        amounts[made_from(code) if made_from(code) in amounts else "other"] += amount
    provisions = (amounts[PARTICIPATING] - bonuses, bonuses, amounts[LINKED], amounts["other"])
    at_risk = sum(float(part.exposures["at_risk"][0]) for part in parts.values())
    floor = asked.mcr_floor
    if floor is None:
        floor = MCR_FLOOR_EUR if currency == "EUR" else 0.0
    return {
        "capital_at_risk": at_risk,
        **minimum_requirement((*provisions, at_risk), required, floor),
    }
