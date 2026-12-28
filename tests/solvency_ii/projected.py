"""Projected books for the Solvency II tests, valued through the second calculations alone.

The changes of section 3 of docs/solvency-ii.md are written out here once more. Nothing is shared
with the run but the projection.
"""

from pathlib import Path

import numpy as np
import second_calculation as second

from avk.api import check
from avk.model.measures.stress import Array
from avk.runs.cases import Case, Shock, case_parameters
from avk.runs.check import run_factory
from avk.runs.config import load_run_config
from avk.runs.solvency_ii import SolvencyII, _kernel
from avk.runs.solvency_ii_cashflows import CASHFLOWS, on_curve, on_rates
from avk.runs.solvency_ii_formulas import ADDED
from avk.runs.stress_capital import _grids, _lower_batch
from avk.runs.valuation import kernel_label

DEATHS = {"ACCIDENTAL_DEATH_RIDER": ("mortality", "morbidity")}
SICKNESS = ("CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER")
EVERY = ("disability", "expenses", "revision")
FIRST_YEAR = {"start": 1, "end": 12}
# The names of the page and of the output.
OUTPUT = {"expenses": "expense", "up": "lapse_up", "down": "lapse_down", "mass": "lapse_mass"}


def changes(product: str, months: int) -> dict[str, Case]:
    """The page's table, as changes that start today."""
    deaths = DEATHS.get(product, ("mortality",))
    table = {
        "mortality": dict.fromkeys(deaths, Shock(0.0, 1.15)),
        "longevity": dict.fromkeys(deaths, Shock(0.0, 0.80)),
        "catastrophe": dict.fromkeys(deaths, Shock(0.0015, 1.0, **FIRST_YEAR)),
        "expenses": {"expense": Shock(0.0, 1.10), "inflation": Shock(0.01, 1.0)},
    }
    if product in SICKNESS:
        windows = (Shock(0.0, 1.35, **FIRST_YEAR), Shock(0.0, 1.25, 13, months - 1))
        table["disability"] = {"morbidity": Shock(0.0, 1.0, windows=windows)}
    if product != "IMMEDIATE_ANNUITY":
        table["up"] = {"lapse": Shock(0.0, 1.5)}
        table["down"] = {"lapse": Shock(0.0, 0.5, maximum_decrease=0.20)}
    return {name: Case(name, shocks) for name, shocks in table.items()}


class Projection:
    """One book on one curve, projected with or without a change, and valued a second time."""

    def __init__(self, config: Path, spots: Array) -> None:
        self.report = check(load_run_config(config))
        self.factory = run_factory(self.report.config)
        self.product = self.factory.made_from
        self.kernel = _kernel(self.factory, "cpu", capital=True)
        self.child, rates = on_curve(self.report, spots)
        self.months = len(rates)
        self.rates = second.monthly_rates(list(spots), self.months)
        self.flows = CASHFLOWS[self.product]
        self.names = {
            name: kernel_label(self.kernel, *source)
            for name, source in {**self.flows.sources(), **self.flows.extra_sources()}.items()
        }
        assert self.report.points is not None
        self.points = self.report.points.frame
        self.policies = self.points.height
        self.parameters = {
            **SolvencyII.parameters,
            **case_parameters(None, self.months),
            ADDED: np.zeros(self.months),
        }
        self.base = self.grid(None)

    def on_monthly_rates(self, rates: list[float]) -> dict[str, Array]:
        self.rates = rates
        self.child = on_rates(self.report, np.array(rates))
        return self.grid(None)

    def net_without_units(self, grid: dict[str, Array], month: int = 0) -> dict[str, float]:
        units = grid.get("unit_reserve", np.zeros((self.policies, self.months)))
        return {
            number: net - float(unit)
            for number, (_, net), unit in zip(
                self.points["Policy_Number"], self.values(grid, month), units[:, month], strict=True
            )
        }

    def mortality_factor(self, policy: int) -> float | Array:
        if self.product in ("TERM", "UNIT_LINKED"):
            return self.points["EMR"][policy]
        if self.product.endswith("_RIDER"):
            return self.report.contexts["be"].params["Qx Mortality Proportion"]
        if self.product == "CREDIT_LIFE":
            table = self.report.contexts["be"].tables["mortality_loadings_credit_life/be"].table
            ages, codes = table.axes
            assert ages.start is not None
            month = self.points["Duration_in_Months"][policy] + np.arange(self.months)
            age = self.points["Age_at_Policy_Start"][policy] + (month - 1) // 12
            column = codes.keys.index(self.points["Support_Code"][policy])
            return table.values[(age - ages.start).clip(0, ages.size - 1), column]
        return 1.0

    def grid(self, case: Case | None) -> dict[str, Array]:
        parameters = {**self.parameters, **case_parameters(case, self.months)}

        def project(lo, hi, params):
            inputs = _lower_batch(self.child, self.kernel, params, lo, hi)
            return _grids(self.kernel, inputs, self.names, batch_size=8192)

        if case is not None and case.name == "catastrophe":
            # Undo just the factor on mortality. Accidental death also moves morbidity.
            rows = []
            for i in range(self.policies):
                addition = parameters["mortality_add"] / self.mortality_factor(i)
                rows.append(project(i, i + 1, {**parameters, "mortality_add": addition}))
            grid = {name: np.concatenate([row[name] for row in rows]) for name in self.names}
        else:
            grid = project(0, self.policies, parameters)
        if case is not None and "reins_premiums" in grid:
            # The treaty keeps its premium and its ceded amount for each policy in force.
            before = self.base["lives_begin"]
            lives = grid["lives_begin"]
            staying = np.divide(lives, before, out=np.zeros_like(before), where=before > 0)
            events = grid["rider_event" if self.product.endswith("RIDER") else "deaths"]
            grid = {
                **grid,
                "reins_premiums": self.base["reins_premiums"] * staying,
                "reins_recoveries": self.base["reins_sum_assured"] * events,
            }
        return grid

    def values(self, grid: dict[str, Array], month: int = 0) -> list[tuple[float, float]]:
        """G and N of each policy at one month end."""
        return [self.value(grid, policy, month) for policy in range(self.policies)]

    def value(self, grid: dict[str, Array], policy: int, month: int) -> tuple[float, float]:
        def row(*columns: str) -> list[float]:
            used = [grid[column][policy] for column in columns if column in self.flows.sources()]
            return [0.0, *np.sum([np.zeros(self.months), *used], axis=0)[1:].tolist()]

        flows = second.Flows(
            premiums=row("premium_income"),
            expenses=row("acquisition_cost", "expense_outgo"),
            ceded=row("reins_premiums"),
            benefits=row("benefit_outgo", "net_cashflows", "total_net_cashflows"),
            claim_expenses=row("claim_expenses", "claim_expense_outgo"),
            recoveries=row("reins_recoveries"),
        )
        units = 0.0
        if self.product == "UNIT_LINKED":  # one net income a month, on top of the units
            flows.benefits = [-income for income in row("mc_net_cf")]
            units = float(grid["unit_reserve"][policy, month])
        G, A = second.best_estimate(flows, self.rates)
        return units + G[month], units + G[month] - A[month]

    def later_expenses(self) -> dict[str, Array]:
        """The with-profits cashflows at the higher level and price growth of the page."""
        inflation = self.report.contexts["mc"].params["expense_inflation"]
        growth = ((1 + inflation + 0.01) / (1 + inflation)) ** (np.arange(self.months) / 12)
        grid = dict(self.base)
        for total, expense in (
            ("acquisition_cost", "acquisition_expense"),
            ("expense_outgo", "maintenance_expense"),
            ("claim_expense_outgo", "claim_expense_outgo"),
        ):
            grid[total] = self.base[total] + self.base[expense] * (1.10 * growth - 1)
        return grid


def surrender_values(book: Projection) -> tuple[list[float], list[float]]:
    """The policies in force today and what each would be paid on surrender."""
    now = {name: values[:, 0] for name, values in book.base.items()}
    if book.product == "UNIT_LINKED":
        lives = now["eligible_reserve_lives"]
        paid = now["unit_reserve"] + lives * now["sv_non_unit_pp"]
    elif book.product == "PARTICIPATING":
        lives = now["active_end"] + now["paid_up_end"]
        paid = now["active_end"] * now["sv_pp"] + now["paid_up_end"] * now["pup_sv_payable"]
    else:
        lives = now.get("lives_end", np.zeros(book.policies))
        paid = lives * now.get("surrender_value_pp", np.zeros(book.policies))
    if book.product == "CREDIT_LIFE":  # back from next month's value, over the months left
        left = now["term_months"] - now["policy_month"]
        for policy in np.flatnonzero((left > 1) & (now["policy_month"] > 0)):
            later = book.base["sv"][policy, 1]
            paid[policy] = lives[policy] * later * left[policy] / (left[policy] - 1)
    each = np.divide(paid, lives, out=np.zeros_like(paid), where=lives > 0)
    return lives.tolist(), each.tolist()


def expected_losses(
    book: Projection, *, share: float, revision: bool, gross: bool = False
) -> dict[str, float]:
    """Today's loss for each change, after reinsurance or before it."""

    def values(grid: dict[str, Array]) -> list[tuple[float, float]]:
        return [(G, G if gross else N) for G, N in book.values(grid)]

    before = values(book.base)
    ones = [1.0] * book.policies  # the projected cashflows are already for the expected policies
    amounts = dict.fromkeys(("mortality", "longevity", "disability", "revision", "up", "down"), 0.0)
    for name, case in changes(book.product, book.months).items():
        shocked = book.grid(case)
        if (book.product, name) == ("PARTICIPATING", "expenses"):
            shocked = book.later_expenses()
        after = values(shocked)
        amounts[name] = second.policy_capital(ones, before, after, name in EVERY)
    lives, paid = surrender_values(book)
    each = [(G / n, N / n) if n else (0.0, 0.0) for n, (G, N) in zip(lives, before, strict=True)]
    mass = second.mass_lapse(lives, each, paid, share)
    if revision:
        extra = {name: np.zeros_like(values) for name, values in book.base.items()}
        extra["net_cashflows"] = extra["total_net_cashflows"] = 0.03 * book.base["payment_outgo"]
        assert book.report.points is not None
        advance = book.report.points.frame["Payment_Advance"].to_list()
        # A payment at the start of a month is worth a month's interest more.
        early = np.array([1.0, *[1 + rate for rate in book.rates[1:]]])
        amounts["revision"] = sum(
            book.value(
                {name: values * early if due else values for name, values in extra.items()}, row, 0
            )[0]
            for row, due in enumerate(advance)
        )
    return {**amounts, "mass": mass}


def expected_life(amounts: dict[str, float]) -> dict[str, float]:
    worst, _ = second.lapse_capital(amounts["up"], amounts["down"], amounts["mass"])
    risks = ("mortality", "longevity", "disability", "expenses", "revision", "catastrophe")
    seven = {**{name: amounts[name] for name in risks}, "lapse": worst}
    return {**amounts, "lapse": worst, "life": second.life_capital(seven)}
