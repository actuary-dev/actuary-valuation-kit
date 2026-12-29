"""Any product's cashflows on the Solvency II curve, and their present values.

Section 1 of docs/solvency-ii.md gives the formulas. The products keep their own projection:
only the investment returns change, and they all become the risk-free forward rate.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from avk.model.measures.reductions import pv
from avk.model.measures.stress import Array
from avk.products.registry import ProductFactory
from avk.products.unit_linked.bindings import ASSET_CLASSES
from avk.runs.check import CheckReport
from avk.runs.solvency_ii_curve import monthly_forwards

# The scenario variables that are investment returns. The reserving basis keeps its own rate.
RETURNS = frozenset(
    {"roi", "reference_forward", "par_fund_return", *(f"ret_{a}" for a in ASSET_CLASSES)}
)
SPOTS = "par_spot_rates"


@dataclass(frozen=True)
class Cashflows:
    """The columns of one product's cashflows, each with the sign that makes it an outgo."""

    basis: str = "be"
    start: Mapping[str, int] = field(
        default_factory=lambda: {"premium_income": -1, "acquisition_cost": 1, "expense_outgo": 1}
    )
    end: Mapping[str, int] = field(
        default_factory=lambda: {"benefit_outgo": 1, "claim_expenses": 1}
    )
    ceded: tuple[str, str] | None = ("reins_premiums", "reins_recoveries")
    # The count of insured events that the reinsurer pays on.
    events: str = "deaths"
    units: str | None = None
    # Who can surrender and what each is paid, for a mass lapse. Units come on top.
    surrender: tuple[tuple[str, str | None], ...] = (("lives_end", None),)
    # What a death in the next month would cost for each policy in force. Units come on top.
    at_risk: tuple[tuple[str, str, int], ...] = (
        ("lives_end", "sum_assured", 1),
        ("lives_end", "reins_sum_assured", -1),
    )
    premiums: str | None = "premium_income"
    # The expenses of business where policyholders bear the investment risk.
    linked_expenses: tuple[str, ...] = ()
    # Expenses at the start and at the end of the month, where the engine's own expense
    # shock does not reach the basis.
    expenses: tuple[tuple[str, ...], tuple[str, ...]] | None = None
    # The number of policies in force, and the parameter that raises expenses with prices.
    in_force: str = "lives_end"
    inflation: str = "Inflation"
    # The amounts a guarantee still has to serve: what its time value runs off with.
    guaranteed: str | None = None
    # Columns that only the life risks read.
    other: tuple[str, ...] = ()

    def columns(self, *, capital: bool) -> tuple[tuple[str, str | None], ...]:
        """Every column that a run reads."""
        return tuple({**self.sources(), **(self.extra_sources() if capital else {})}.values())

    def sources(self) -> dict[str, tuple[str, str | None]]:
        names = (
            *self.start,
            *self.end,
            *(self.ceded or ()),
            *((self.units,) if self.units else ()),
        )
        return {name: (name, self.basis) for name in names}

    def treaty(self) -> tuple[str, str]:
        """What a treaty's premiums and recoveries follow after a change."""
        return "lives_begin", self.events

    def extra_sources(self) -> dict[str, tuple[str, str | None]]:
        """What the life risks read besides the cashflows, from the unchanged projection."""
        pairs = (*self.surrender, *(self.expenses or ()))
        names = [name for pair in pairs for name in pair if name is not None]
        if self.ceded is not None:
            names += [*self.treaty(), "reins_sum_assured"]
        names += [name for lives, amount, _ in self.at_risk for name in (lives, amount)]
        names += [name for name in (self.premiums, self.guaranteed) if name]
        names += self.linked_expenses
        return {name: (name, self.basis) for name in dict.fromkeys((*names, *self.other))}


SAVINGS = (("lives_end", "surrender_value_pp"),)
ACCOUNT = (("lives_end", "death_benefit_pp", 1),)
INSURED_EVENT = (("lives_end", "reinsured_benefit", 1), ("lives_end", "reins_sum_assured", -1))
CLAIMS_IN_PAYMENT = Cashflows(
    events="rider_event",
    at_risk=INSURED_EVENT,
    other=("claim_stock", "q", "base_premium_due"),
)


CASHFLOWS: Mapping[str, Cashflows] = {
    "TERM": Cashflows(),
    "ACCIDENTAL_DEATH_RIDER": Cashflows(events="rider_event", at_risk=INSURED_EVENT),
    "CREDIT_LIFE": Cashflows(
        surrender=(("lives_end", "sv"),), other=("term_months", "policy_month")
    ),
    "NONPAR_SAVINGS": Cashflows(surrender=SAVINGS, at_risk=ACCOUNT),
    "UNIVERSAL_LIFE": Cashflows(
        surrender=SAVINGS, at_risk=ACCOUNT, guaranteed="account_end_in_force"
    ),
    "CRITICAL_ILLNESS_RIDER": CLAIMS_IN_PAYMENT,
    "DISABILITY_RIDER": CLAIMS_IN_PAYMENT,
    # One net amount a month, carried to the month's end at the same rate that discounts it.
    "IMMEDIATE_ANNUITY": Cashflows(
        start={},
        end={"net_cashflows": 1},
        ceded=None,
        surrender=(),
        at_risk=(),
        premiums=None,
        other=("payment_outgo",),
    ),
    "DEFERRED_ANNUITY": Cashflows(
        start={},
        end={"total_net_cashflows": 1},
        ceded=None,
        surrender=SAVINGS,
        at_risk=ACCOUNT,
        premiums="premiums",
        other=("payment_outgo",),
    ),
    "UNIT_LINKED": Cashflows(
        "mc",
        start={},
        end={"mc_net_cf": -1},
        ceded=None,
        units="unit_reserve",
        guaranteed="unit_reserve",
        in_force="eligible_reserve_lives",
        surrender=(("eligible_reserve_lives", "sv_non_unit_pp"),),
        at_risk=(("eligible_reserve_lives", "death_strain_pp", 1),),
        linked_expenses=("acquisition_cost", "expense_outgo", "claim_expenses"),
    ),
    # Its bonuses on this basis do not answer to experience, so a change leaves them as they are.
    "PARTICIPATING": Cashflows(
        "mc",
        end={"benefit_outgo": 1, "claim_expense_outgo": 1},
        ceded=None,
        inflation="expense_inflation",
        surrender=(("active_end", "sv_pp"), ("paid_up_end", "pup_sv_payable")),
        at_risk=(("active_end", "death_benefit", 1), ("paid_up_end", "pup_death_payable", 1)),
        expenses=(("acquisition_expense", "maintenance_expense"), ("claim_expense_outgo",)),
        other=(
            "deaths_active",
            "deaths_paid_up",
            "maturities_active",
            "maturities_paid_up",
            "death_benefit",
            "sa_on_death",
            "maturity_benefit",
            "guaranteed_benefit",
            "rb_vested",
            "pup_rb_open",
            "pup_tb_rate",
        ),
    ),
}


@dataclass(frozen=True)
class CurveSpots:
    """The spot rate at each month whose discount factor is exactly the curve's."""

    rates: Array

    def schedule(self, horizon: int) -> Array:
        months = np.arange(horizon)
        logs = np.cumsum(np.log1p(self.rates[:horizon]))
        spots: Array = np.expm1(12 * logs / np.maximum(months, 1))
        spots[0] = spots[1] if horizon > 1 else 0.0
        return spots


def on_curve(report: CheckReport, spots: Array) -> tuple[CheckReport, Array]:
    """One product's checked inputs with every investment return on the curve, and the
    monthly rates that discount its cashflows."""
    rates = monthly_forwards(spots, report.config.projection_term * 12)
    return on_rates(report, rates), rates


def on_rates(report: CheckReport, rates: Array) -> CheckReport:
    """One product's checked inputs with every investment return at the monthly `rates`."""
    assert report.scenarios is not None
    scenarios = replace(
        report.scenarios,
        variables={
            name: rates[None, :] if name in RETURNS else values
            for name, values in report.scenarios.variables.items()
        },
    )
    curve: Any = CurveSpots(rates)
    contexts = {
        basis: context.model_copy(update={"curves": {**context.curves, SPOTS: curve}})
        if SPOTS in context.curves
        else context
        for basis, context in report.contexts.items()
    }
    return replace(report, scenarios=scenarios, contexts=contexts, dumps={})


@dataclass(frozen=True)
class Value:
    """Present values of a block of policies at every month end, and the recoverable times its
    modified duration at the valuation date."""

    gross: Array
    recoverable: Array
    duration: Array

    @property
    def net(self) -> Array:
        return self.gross - self.recoverable


def outgo(grid: Mapping[str, Array], signs: Mapping[str, int]) -> Array:
    """The columns of `signs`, added up as money that the insurer pays."""
    total = np.zeros(next(iter(grid.values())).shape)
    for name, sign in signs.items():
        total += sign * grid[name]
    return total


def present_values(factory: ProductFactory, grid: Mapping[str, Array], rates: Array) -> Value:
    """G(s), A(s) and M of the method page for one block of policies."""
    flows = CASHFLOWS[factory.made_from]
    shape = next(iter(grid.values())).shape
    gross = pv(outgo(grid, flows.end), rates)
    if flows.start:
        gross += pv(outgo(grid, flows.start), rates, start=True)
    if flows.units is not None:
        gross += grid[flows.units]
    if flows.ceded is None:
        return Value(gross, np.zeros(shape), np.zeros(shape[0]))
    premiums, recoveries = (grid[name] for name in flows.ceded)
    recoverable = pv(recoveries, rates) - pv(premiums, rates, start=True)
    return Value(gross, recoverable, treaty_duration(factory, grid, rates))


def treaty_duration(factory: ProductFactory, grid: Mapping[str, Array], rates: Array) -> Array:
    """M of the method page for each policy."""
    ceded = CASHFLOWS[factory.made_from].ceded
    if ceded is None:
        return np.zeros(len(next(iter(grid.values()))))
    premiums, recoveries = (grid[name] for name in ceded)
    weights = _duration_weights(rates)
    duration: Array = (recoveries[:, 1:] * weights[1:]).sum(axis=1)
    duration -= (premiums[:, 1:] * weights[:-1]).sum(axis=1)
    return duration


def values_at(
    factory: ProductFactory, grid: Mapping[str, Array], rates: Array, month: int
) -> tuple[Array, Array]:
    """G(s) and N(s) of the method page at one month end, without the other months."""
    flows = CASHFLOWS[factory.made_from]
    ends = np.cumprod(1 / (1 + rates[month + 1 :]))
    starts = np.append(1.0, ends[:-1])

    def worth(name: str, factors: Array) -> Array:
        value: Array = np.einsum("pt,t->p", grid[name][:, month + 1 :], factors)
        return value

    gross = np.zeros(len(next(iter(grid.values()))))
    for name, sign in flows.end.items():
        gross += sign * worth(name, ends)
    for name, sign in flows.start.items():
        gross += sign * worth(name, starts)
    if flows.units is not None:
        gross += grid[flows.units][:, month]
    if flows.ceded is None:
        return gross, gross
    premiums, recoveries = flows.ceded
    return gross, gross - worth(recoveries, ends) + worth(premiums, starts)


def _duration_weights(rates: Array) -> Array:
    """(t / 12) v(t) / (1 + z(t)): the modified-duration weight of 1 paid at month end t."""
    months = np.arange(len(rates))
    weights: Array = (
        months / 12 / np.cumprod(1 + rates) / (1 + CurveSpots(rates).schedule(len(rates)))
    )
    return weights


def default_adjustment(duration: float, probability: float | None) -> float:
    """The expected loss if the reinsurer defaults (DR 61): zero without a probability."""
    if probability is None:
        return 0.0
    return max(0.5 * probability / (1 - probability) * duration, 0.0)
