"""The life underwriting risks against a second calculation.

Today's losses: the changes of section 3 of docs/solvency-ii.md are written out here once more, the
projected cashflows go through `second_calculation.py`, and nothing is shared with the run but the
projection. Later years: a change that lasts for good is projected from today, valued per policy
still in force and put back on the unchanged number of policies, which the run never does.
"""

import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import second_calculation as second

from avk.api import ConfigError, check, run
from avk.model.measures.stress import Array
from avk.runs.cases import Case, Shock, case_parameters
from avk.runs.check import run_factory
from avk.runs.config import load_run_config
from avk.runs.solvency_ii import SolvencyII, _kernel
from avk.runs.solvency_ii_cashflows import CASHFLOWS, on_curve
from avk.runs.solvency_ii_life import CORRELATION, life_capital, life_losses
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
        self.policies = self.report.points.frame.height
        self.base = self.grid(None)

    def grid(self, case: Case | None) -> dict[str, Array]:
        parameters = {**SolvencyII.parameters, **case_parameters(case, self.months)}
        inputs = _lower_batch(self.child, self.kernel, parameters, 0, self.policies)
        grid = _grids(self.kernel, inputs, self.names, batch_size=8192)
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
        paid = lives * now.get("sv", now.get("surrender_value_pp", np.zeros(book.policies)))
    each = np.divide(paid, lives, out=np.zeros_like(paid), where=lives > 0)
    return lives.tolist(), each.tolist()


def expected_capital(book: Projection, *, share: float, revision: bool) -> dict[str, float]:
    before = book.values(book.base)
    ones = [1.0] * book.policies  # the projected cashflows are already for the expected policies
    amounts = dict.fromkeys(("mortality", "longevity", "disability", "revision", "up", "down"), 0.0)
    for name, case in changes(book.product, book.months).items():
        shocked = book.grid(case)
        if (book.product, name) == ("PARTICIPATING", "expenses"):
            shocked = book.later_expenses()
        after = book.values(shocked)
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
    worst, _ = second.lapse_capital(amounts["up"], amounts["down"], mass)
    risks = ("mortality", "longevity", "disability", "expenses", "revision", "catastrophe")
    seven = {**{name: amounts[name] for name in risks}, "lapse": worst}
    return {**amounts, "mass": mass, "lapse": worst, "life": second.life_capital(seven)}


@pytest.mark.parametrize("version", ["before_2027", "from_2027"])
@pytest.mark.parametrize("product", sorted(CASHFLOWS))
def test_every_product_agrees_with_the_second_calculation(run_file, curve, product, version):
    group, annuity = version == "from_2027", product.endswith("ANNUITY")
    config = run_file(
        product,
        f"life_{version}",
        Rule_Version=version,
        Capital={
            "Group_Business": [product] if group else [],
            "Annuities_Open_To_Revision": [product] if annuity else [],
        },
    )
    result = run(config)
    frame = pl.read_csv(config.parent / f"life_{version}" / "solvency_ii_capital.csv")
    actual = {(p, i): a for p, i, a in frame.select("Product", "Item", "AMOUNT").iter_rows()}

    book = Projection(config, np.array(pl.read_csv(curve)["rate"]))
    expected = expected_capital(book, share=0.70 if group else 0.40, revision=annuity)
    scale = abs(sum(G for G, _ in book.values(book.base)))
    assert expected["life"] > 0
    for name, amount in expected.items():
        item = OUTPUT.get(name, name)
        assert actual[product, item] == pytest.approx(amount, rel=1e-6, abs=1e-8 * scale), item
        assert actual["All", item] == actual[product, item]
    assert any("life underwriting risks alone" in note for note in result.notes)
    assert any("prescribed" in note for note in result.notes) == (product == "CREDIT_LIFE")


@pytest.mark.parametrize("product", ["TERM", "NONPAR_SAVINGS", "UNIVERSAL_LIFE"])
def test_a_later_year_is_the_change_put_back_on_the_policies_expected_then(
    run_file, curve, product
):
    config = _started_only(run_file(product, "later", Capital={}))
    spots, year = np.array(pl.read_csv(curve)["rate"]), 5
    book = Projection(config, spots)
    unchanged = {**SolvencyII.parameters, **case_parameters(None, book.months)}
    found = life_losses(book.report, book.factory, book.kernel, spots, unchanged, years=year + 1)
    month, scale = 12 * year, np.abs(book.base["benefit_outgo"]).sum()
    before = book.values(book.base, month)
    lives = book.base["lives_end"][:, month]

    def each(case: Case, at: int) -> tuple[list[tuple[float, float]], Array]:
        """The value of each policy in force at the end of month `at`, and how many there are."""
        grid = book.grid(case)
        count = grid["lives_end"][:, at]
        pairs = zip(book.values(grid, at), count, strict=True)
        return [(G / n, N / n) if n > 0 else (0.0, 0.0) for (G, N), n in pairs], count

    per_policy = [
        (G / n, N / n) if n > 0 else (0.0, 0.0) for (G, N), n in zip(before, lives, strict=True)
    ]
    table = changes(product, book.months)
    for name in ("mortality", "longevity", "up", "down"):
        after, _ = each(table[name], month)
        loss = second.policy_capital(lives.tolist(), per_policy, after, False)
        item = OUTPUT.get(name, name)
        assert max(found.net[item][year], 0) == pytest.approx(loss, rel=1e-6, abs=1e-8 * scale), (
            item
        )

    # The catastrophe lasts a year: charge it for ever, then take it back from the next year on.
    forever = Case("for ever", {"mortality": Shock(0.0015, 1.0)})
    (now, count), (then, left) = each(forever, month), each(forever, month + 12)
    after_a_year = book.base["lives_end"][:, month + 12]
    later = [
        (G / n, N / n) if n > 0 else (0.0, 0.0)
        for (G, N), n in zip(book.values(book.base, month + 12), after_a_year, strict=True)
    ]
    rates = [0.0, *book.rates[month + 1 : month + 13]]
    after = []
    for policy in range(book.policies):
        staying = left[policy] / count[policy] if count[policy] > 0 else 0.0
        after.append(
            tuple(
                second.restarted(
                    [now[policy][side], then[policy][side]],
                    [0.0, later[policy][side]],
                    [staying, 0.0],
                    rates,
                )[0]
                for side in (0, 1)
            )
        )
    loss = second.policy_capital(lives.tolist(), per_policy, after, False)
    assert max(found.net["catastrophe"][year], 0) == pytest.approx(loss, rel=1e-6, abs=1e-8 * scale)


def _started_only(config: Path) -> Path:
    """The same run on the policies already in force today."""
    raw = json.loads(config.read_text(encoding="utf-8"))
    policies = pl.read_csv(config.parent / "policies.csv", infer_schema=False)
    policies.filter(pl.col("Policy Start Date") <= raw["Valuation_Date"]).write_csv(
        config.parent / "started.csv"
    )
    text = json.dumps(raw).replace("policies.csv", "started.csv")
    path = config.with_name("started.json")
    path.write_text(text, encoding="utf-8")
    return path


def test_the_life_capital_by_hand():
    nil = np.zeros(1)
    losses = {
        "mortality": np.array([3.0]),
        "longevity": np.array([-1.0]),  # a gain needs no capital
        "disability": nil,
        "expense": np.array([4.0]),
        "revision": nil,
        "lapse_up": np.array([1.0]),
        "lapse_down": np.array([-2.0]),
        "lapse_mass": np.array([2.0]),
        "catastrophe": nil,
    }
    capital = life_capital(losses)
    assert capital["lapse"][0] == 2.0
    # 9 + 16 + 4 + 2 (0.25 x 3 x 4 + 0.5 x 4 x 2) = 43
    assert capital["life"][0] == pytest.approx(43**0.5, rel=1e-15)
    assert (CORRELATION == CORRELATION.T).all()


def test_a_wrong_product_name_is_refused_before_any_projection(run_file):
    for field, name in (("Group_Business", "TREM"), ("Annuities_Open_To_Revision", "TERM")):
        with pytest.raises(ConfigError, match=f"{field}: {name} is not one of"):
            check(run_file("TERM", "misnamed", Capital={field: [name]}))
