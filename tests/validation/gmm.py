"""IFRS 17 general measurement and stress capital in plain Python, one policy at a time.

Written from the standard (paragraphs 32-52 and 60-70A) and the documented conventions
(docs/output-conventions.md). It shares no code with the engine. Every list starts at the
valuation date (month 0, no cash flow). Costs are positive and income is negative.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from math import prod, sqrt

Columns = dict[str, list[float]]
Rates = Sequence[float]


def value(amounts: Sequence[float], rates: Rates, at: int, start: bool = False) -> float:
    """What the amounts after month `at` are worth at its end, added up one by one.

    An amount of month s is paid at that month's end, or at its start. Discounting multiplies
    the monthly rates between the two dates.
    """
    total, factor = 0.0, 1.0
    for s in range(at + 1, len(amounts)):
        if start:
            total += amounts[s] * factor
            factor /= 1 + rates[s]
        else:
            factor /= 1 + rates[s]
            total += amounts[s] * factor
    return total


def add(*columns: Sequence[float]) -> list[float]:
    return [sum(row) for row in zip(*columns, strict=True)]


def less(one: Sequence[float], other: Sequence[float]) -> list[float]:
    return [a - b for a, b in zip(one, other, strict=True)]


@dataclass(frozen=True)
class Measured:
    """Present values of one policy at the end of one month, on one set of rates."""

    bel: float
    ra: float
    ri_bel: float
    ri_ra: float
    claims: float
    recoveries: float
    premiums: float
    acquisition: float
    maintenance: float
    coverage: float

    @property
    def fcf(self) -> float:
        return self.bel + self.ra

    @property
    def ri_fcf(self) -> float:
        return self.ri_bel + self.ri_ra


def measure(v: Columns, rates: Rates, ratio: float, ri_ratio: float, at: int = 0) -> Measured:
    """Paragraph 33: claims at the end of a month; premiums and expenses at its start. The
    risk adjustment is a share of the claims, that of the reinsurance a share of recoveries."""
    claims = value(v["claims"], rates, at)
    recoveries = value(v["ri_recoveries"], rates, at)
    premiums = value(v["premiums"], rates, at, start=True)
    acquisition = value(v["acquisition"], rates, at, start=True)
    maintenance = value(v["maintenance"], rates, at, start=True)
    settling = value(v["claim_expense"], rates, at)
    return Measured(
        claims + settling + acquisition + maintenance - premiums,
        ratio * claims,
        value(v["ri_premiums"], rates, at) - recoveries,
        ri_ratio * recoveries,
        claims,
        recoveries,
        premiums,
        acquisition,
        maintenance,
        value(v["coverage"], rates, at),
    )


@dataclass
class Balances:
    """The four balances that roll. Reinsurance held is a signed cost."""

    csm: float = 0.0
    loss_component: float = 0.0
    ri_csm: float = 0.0
    loss_recovery_component: float = 0.0

    def __add__(self, other: "Balances") -> "Balances":
        return Balances(*(getattr(self, n) + getattr(other, n) for n in NAMES))

    def times(self, factor: float) -> "Balances":
        return Balances(*(getattr(self, n) * factor for n in NAMES))


NAMES = ("csm", "loss_component", "ri_csm", "loss_recovery_component")


def share_recovered(recoveries: float, claims: float) -> float:
    """The share of the claims the reinsurer is expected to pay (paragraph B119D)."""
    return min(max(recoveries / claims, 0.0), 1.0) if claims > 0 else 0.0


def recognise(m: Measured) -> Balances:
    """First recognition: a net inflow is a margin (38), a net outflow a loss (47). The held
    contract's margin takes the loss it recovers (66A)."""
    loss = max(m.fcf, 0.0)
    recovered = loss * share_recovered(m.recoveries, m.claims)
    return Balances(max(-m.fcf, 0.0), loss, m.ri_fcf + recovered, recovered)


def grown(rates: Rates) -> float:
    return prod(1 + r for r in rates)


@dataclass
class Group:
    """One portfolio, cohort and profitability group through one reporting period."""

    opening: Balances
    # Rates of the period's months for the balances brought forward.
    rates: Rates = ()
    new: Balances = field(default_factory=Balances)
    new_interest: Balances = field(default_factory=Balances)
    # Fulfilment cash flows at the closing date: as expected at the start for the policies then
    # in force, as they are for those still in force, for all policies at the old assumptions,
    # and at the new ones.
    expected: tuple[float, float] = (0.0, 0.0)
    actual: tuple[float, float] = (0.0, 0.0)
    before: tuple[float, float] = (0.0, 0.0)
    after: tuple[float, float] = (0.0, 0.0)
    recovered_before: float = 0.0
    recovered_after: float = 0.0
    provided_cover: float = 0.0
    future_cover: float = 0.0
    released: float = 0.0
    future_outflows: float = 0.0
    had_policies: bool = True


def roll(g: Group) -> dict[str, Balances]:
    """Paragraphs 44 and 66: interest at the locked-in rate, changes of future service, and
    last the release for the service of the period (B119)."""
    moves = {"opening": g.opening, "new_business": g.new}
    rate = grown(g.rates) - 1 if g.had_policies else 0.0
    moves["interest"] = g.opening.times(rate) + g.new_interest
    now = g.opening + g.new + moves["interest"]
    for step, old, new, recovered in (
        ("experience", g.expected, g.actual, g.recovered_before),
        ("assumptions", g.before, g.after, g.recovered_after),
    ):
        worse, ri_worse = new[0] - old[0], new[1] - old[1]
        # A rise first uses up the margin, then makes a loss; a fall first reverses the loss.
        margin = now.csm - now.loss_component - worse
        csm, loss = max(margin, 0.0), max(-margin, 0.0)
        kept = now.loss_recovery_component
        if step == "experience":
            kept += (loss - now.loss_component) * recovered if g.had_policies else 0.0
        else:
            # The whole loss brought forward is recovered at the new share.
            kept += loss * recovered - now.loss_component * g.recovered_before
        if step == "assumptions" or g.had_policies:
            kept = min(max(kept, 0.0), loss * recovered)
        change = Balances(
            csm - now.csm,
            loss - now.loss_component,
            ri_worse + kept - now.loss_recovery_component,
            kept - now.loss_recovery_component,
        )
        moves[step] = change
        now = now + change
    total = g.provided_cover + g.future_cover
    service = g.provided_cover / total if total > 0 else 0.0
    outflows = g.released + g.future_outflows
    spent = g.released / outflows if outflows > 0 else 0.0
    moves["release"] = Balances(
        -now.csm * service,
        -now.loss_component * spent,
        -now.ri_csm * service,
        -now.loss_recovery_component * spent,
    )
    moves["closing"] = now + moves["release"]
    return moves


def cover_provided(v: Columns, rates: Rates, months: int, left: bool) -> float:
    """Cover given in the first `months`, valued at the period end. A policy still there gave
    its full cover; one that left gave it until a month the projection thinks likely."""
    lives = [end / v["end"][0] for end in v["end"][: months + 1]]
    total = 0.0
    for t in range(1, months + 1):
        if not lives[t] > 0:
            continue
        in_force = v["coverage"][t] / lives[t]
        if left:
            gone = 1 - lives[months]
            in_force *= (lives[t] - lives[months]) / gone if gone > 1e-12 else 1 - t / months
        total += in_force * grown(rates[t + 1 : months + 1])
    return total


def outflows_released(v: Columns, rates: Rates, months: int, ra: tuple[float, float]) -> float:
    """Expected claims and expenses of the period and the risk adjustment it frees."""
    total = ra[0] * grown(rates[1 : months + 1]) - ra[1]
    for t in range(1, months + 1):
        total += (v["claims"][t] + v["claim_expense"][t]) * grown(rates[t + 1 : months + 1])
        total += v["maintenance"][t] * grown(rates[t : months + 1])
    return total


# --- stress capital ---------------------------------------------------------------------


def per_life(amounts: Sequence[float], lives: Sequence[float]) -> list[float]:
    """Nobody left: no value, and no capital either."""
    return [a / n if n else 0.0 for a, n in zip(amounts, lives, strict=True)]


def revalued(base: Columns, stressed: Columns, covered: str = "end") -> list[float]:
    """Capital of a lasting stress: the rise of the liability of each life in force."""
    old = per_life(base["liability"], base["lives"])
    new = per_life(stressed["liability"], stressed["lives"])
    return [
        max(b - a, 0.0) * n for a, b, n in zip(old, new, base[covered], strict=True)
    ]


def at_once(
    base: Columns, paid: Callable[[int], float], share: float, covered: str = "end"
) -> list[float]:
    """Capital of an event: a share of the lives is paid today instead of kept."""
    old = per_life(base["liability"], base["lives"])
    return [share * max(paid(t) - old[t], 0.0) * n for t, n in enumerate(base[covered])]


def diversify(risks: dict[str, float], correlation: dict[str, dict[str, float]]) -> float:
    square = sum(correlation[a][b] * risks[a] * risks[b] for a in risks for b in risks)
    return sqrt(max(square, 0.0))


def cost_of_holding(capital: Sequence[float], rates: Rates, yearly: float) -> list[float]:
    """The value of the cost of every later month's capital, paid at month ends."""
    cost = [c * yearly / 12 for c in capital]
    return [value(cost, rates, t) for t in range(len(cost))]
