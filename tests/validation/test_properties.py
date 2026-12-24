"""Statements that must hold for any book, tried on random demo books of all eleven products.

None of them needs a second calculation of the figures. `AVK_BOOK_SEEDS=1,2,3` tries other books.
"""

import json
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

from avk.api import run
from avk.demo.generate import generate

from .book import agree

SEEDS = [int(s) for s in os.environ.get("AVK_BOOK_SEEDS", "20260101").split(",")]
SIZE = 12
STEP = "Projection_Step"
Flows = tuple[tuple[str, ...], tuple[str, ...]]
INSURED: Flows = (("LIVES_SO_BEGIN",), ("LIVES_SO_END", "DEATHS", "LAPSES", "MATURITIES"))
ACCOUNT = (("LIVES_SO_BEGIN",), ("LIVES_SO_END", "DEATHS", "SURRENDERS", "MATURITIES"))


def with_exits(flows: Flows, *more: str) -> Flows:
    return flows[0], flows[1] + more


@dataclass(frozen=True)
class Product:
    lives: tuple[Flows, ...]
    # Amounts in the policy data, and the figures that must move in proportion to them.
    amounts: tuple[str, ...]
    proportional: tuple[str, ...]
    bases: tuple[str, ...] = ("RESERVING", "BE")
    number: str = "Policy Number"
    ledger: bool = False
    # A present value at each month end, the flows it adds up, and what a higher death rate does
    # to it. For most products it is the value of premiums less outgo, for annuities of payments.
    value: str = "MCEV_BEL_BE"
    flow: str = "MCEV_NET_CF_BE"
    more_deaths_lower_it: bool = True
    mortality: str = "mortality"


FLOWS = ("PREMIUMS", "DEATH_BENEFITS")
RIDER = ("Sum Assured", "Premium Amount", "Rider Premium", "Base Premium")
PRODUCTS = {
    "TERM": Product((INSURED,), ("Sum Assured", "Premium Amount"), FLOWS),
    "CREDIT_LIFE": Product(
        (INSURED,),
        ("Loan Amount", "EMI amount", "Premium"),
        (*FLOWS, "SURRENDER_BENEFITS"),
        number="Policy ID",
        more_deaths_lower_it=False,  # its death rate is prescribed
    ),
    "ACCIDENTAL_DEATH_RIDER": Product((INSURED,), RIDER, ("PREMIUMS",), more_deaths_lower_it=False),
    "CRITICAL_ILLNESS_RIDER": Product(
        (with_exits(INSURED, "CRITICAL_ILLNESS"),),
        RIDER,
        ("PREMIUMS", "CI_BENEFIT", "WOP_BENEFIT"),
        more_deaths_lower_it=False,
    ),
    "DISABILITY_RIDER": Product(
        (with_exits(INSURED, "DISABILITY"),),
        RIDER,
        ("PREMIUMS", "WOP_BENEFIT"),
        more_deaths_lower_it=False,
    ),
    "IMMEDIATE_ANNUITY": Product(
        (
            (("ANNUITANTS_BEGIN",), ("ANNUITANTS_END", "DEATHS", "TERMINAL_EXITS")),
            (("ANNUITANTS_BEGIN", "GUARANTEE_BEGIN"), ("IN_FORCE_END", "CONTRACT_EXITS")),
        ),
        ("Single Premium", "Monthly Income"),
        ("PAYMENTS",),
        value="CASHFLOWS_RESERVE_BE",
        flow="CASHFLOWS_NET_CASHFLOWS_BE",
        mortality="annuitant_mortality",
    ),
    "NONPAR_SAVINGS": Product(
        (ACCOUNT,),
        ("Premium Amount", "Maturity Sum Assured", "Death Sum Assured", "Premiums Paid to Date"),
        (*FLOWS, "MATURITY_BENEFITS", "SURRENDER_BENEFITS"),
        ledger=True,
        more_deaths_lower_it=False,
    ),
    "DEFERRED_ANNUITY": Product(
        (
            (
                ("LIVES_SO_BEGIN",),
                ("LIVES_SO_END", "DEFERRAL_DEATHS", "SURRENDERS", "VESTINGS"),
            ),
            (
                ("ANNUITANTS_BEGIN", "VESTINGS"),
                ("ANNUITANTS_END", "ANNUITANT_DEATHS", "TERMINAL_EXITS"),
            ),
        ),
        ("Premium Amount", "Account Value", "Premiums Paid to Date", "Monthly Income"),
        ("PREMIUMS",),  # the account also carries a fixed charge
        ledger=True,
        value="CASHFLOWS_RESERVE_BE",
        flow="CASHFLOWS_NET_CASHFLOWS_BE",
        mortality="annuitant_mortality",
    ),
    "UNIVERSAL_LIFE": Product(
        (with_exits(ACCOUNT, "DEPLETION_LAPSES"),),
        (),  # a fixed monthly charge decides when a small account runs out
        (),
        ledger=True,
        more_deaths_lower_it=False,
    ),
    "PARTICIPATING": Product(
        (
            (
                ("ACTIVE_BEGIN",),
                (
                    "ACTIVE_END",
                    "DEATHS_ACTIVE",
                    "LAPSES_NV",
                    "CONVERSIONS",
                    "MATURITIES_ACTIVE",
                    "SURRENDERS_ACTIVE",
                ),
            ),
            (
                ("PAID_UP_BEGIN", "CONVERSIONS"),
                ("PAID_UP_END", "DEATHS_PAID_UP", "MATURITIES_PAID_UP", "SURRENDERS_PAID_UP"),
            ),
        ),
        (
            "Annualised Premium",
            "Sum Assured",
            "Paid Up Sum Assured",
            "Premiums Paid To Date",
            "Vested Reversionary Bonus",
            "Opening Asset Share",
        ),
        ("PREMIUM_INCOME",),
        ("RESERVING", "BE", "MC"),
        more_deaths_lower_it=False,
    ),
    "UNIT_LINKED": Product(
        (
            (
                ("LIVES_ACTIVE_BEGIN",),
                (
                    "LIVES_ACTIVE_END",
                    "DEATHS_ACTIVE",
                    "EXITS_ACTIVE_PAID",
                    "TRANSFERS_TO_DPF",
                    "TRANSFERS_TO_PAID_UP",
                    "MATURITIES_ACTIVE",
                ),
            ),
            (
                ("LIVES_PAID_UP_BEGIN", "TRANSFERS_TO_PAID_UP"),
                (
                    "LIVES_PAID_UP_END",
                    "DEATHS_PAID_UP",
                    "SURRENDERS_PAID_UP",
                    "EXPIRIES_PAID_UP",
                    "MATURITIES_PAID_UP",
                ),
            ),
            (
                ("LIVES_DPF_BEGIN", "TRANSFERS_TO_DPF"),
                ("LIVES_DPF_END", "DEATHS_DPF", "EXITS_DPF_LOCK_IN"),
            ),
        ),
        (),
        (),
        ("RESERVING", "BE", "MC"),
        more_deaths_lower_it=False,
    ),
}


class Trial:
    """One random book, and the runs of its variations."""

    def __init__(self, folder: Path, code: str, seed: int) -> None:
        self.folder, self.code, self.product = folder, code, PRODUCTS[code]
        path = generate(folder, code, SIZE, seed)
        self.config: dict[str, Any] = json.loads(path.read_text())
        self.config["Output_seriatim_cf_flag"] = 1
        self.policies = pl.read_csv(folder / "policies.csv")
        self.done: dict[str, tuple[pl.DataFrame, pl.DataFrame]] = {}

    def value(
        self,
        name: str = "base",
        policies: pl.DataFrame | None = None,
        tables: dict[str, Callable[[pl.DataFrame], pl.DataFrame]] | None = None,
        **settings: object,
    ) -> tuple[pl.DataFrame, pl.DataFrame]:
        """The monthly totals and the monthly figures of each policy."""
        if name in self.done:
            return self.done[name]
        config = json.loads(json.dumps({**self.config, **settings}))
        folder = self.folder / name
        folder.mkdir()
        replace = config["Inputs"]["Replace"]
        changes = dict(tables or {})
        if policies is not None:
            entry = next(k for k, e in replace.items() if Path(e["Path"]).name == "policies.csv")
            changes[entry] = lambda _: policies
            if "policy_funds_ul" in replace:
                kept = policies.select("Policy Number")
                changes["policy_funds_ul"] = lambda f: f.join(kept, "Policy Number", "semi")
        for entry, change in changes.items():
            source = Path(replace[entry]["Path"])
            change(pl.read_csv(source)).write_csv(folder / source.name)
            replace[entry]["Path"] = str(folder / source.name)
        (folder / "run.json").write_text(json.dumps(config))
        files = run(folder / "run.json", output=folder / "output").files
        frames = [pl.read_csv(f, infer_schema_length=None) for f in files if f.suffix == ".csv"]
        totals = next(f for f in frames if STEP in f.columns and "Policy_Number" not in f.columns)
        monthly = next(f for f in frames if {STEP, "Policy_Number"} <= set(f.columns))
        self.done[name] = totals, monthly
        return self.done[name]


@pytest.fixture(
    scope="module",
    params=[(code, seed) for code in PRODUCTS for seed in SEEDS],
    ids=lambda p: f"{p[0]}-{p[1]}",
)
def trial(request, tmp_path_factory):
    code, seed = request.param
    return Trial(tmp_path_factory.mktemp(f"{code}{seed}"), code, seed)


# Figures that go on after the last policy has ended, and rightly: the ceded cover of one policy,
# which no life carries any more; the count of past claimants and their deaths, whose waiver has
# ended; and the free assets of a participating fund, which belong to no policy.
GOES_ON = (
    "REINS_SUM_ASSURED",
    "DECREMENTS_CUMULATIVE_",
    "_OUT_OF_",
    "CASHFLOWS_ESTATE_",
    "CASHFLOWS_FUND_ASSETS_",
)


def additive(names: Iterable[str]) -> list[str]:
    """Figures that are sums over policies: not averages, rates or amounts for one policy."""
    return [n for n in names if n != STEP and "_PP" not in n and "RATIO" not in n]


def test_every_life_is_somewhere(trial):
    totals, monthly = trial.value()
    for frame, scale in ((totals, SIZE), (monthly, 1)):
        for suffix in trial.product.bases:
            for sources, uses in trial.product.lives:
                left, right = (
                    sum(frame[f"DECREMENTS_{n}_{suffix}"].to_numpy() for n in names)
                    for names in (sources, uses)
                )
                np.testing.assert_allclose(left, right, rtol=0, atol=1e-10 * scale)
    lives = monthly.select(pl.selectors.starts_with("DECREMENTS_"))
    assert lives.min_horizontal().min() >= -1e-10
    assert lives.max_horizontal().max() <= 1 + 1e-10


def test_the_next_month_opens_where_the_last_one_closed(trial):
    _, monthly = trial.value()
    monthly = monthly.sort("Policy_Number", STEP)
    for suffix in trial.product.bases:
        for sources, uses in trial.product.lives:
            begin, end = (f"DECREMENTS_{n}_{suffix}" for n in (sources[0], uses[0]))
            if not end.removesuffix(f"_{suffix}").endswith("_END") or "IN_FORCE" in end:
                continue
            before = pl.col(end).shift(1).over("Policy_Number")
            rows = monthly.filter(pl.col(STEP) > 1).height
            moved = monthly.with_columns(before=before).filter(pl.col(STEP) > 1)
            assert moved.height == rows > 0
            np.testing.assert_allclose(moved[begin], moved["before"], rtol=0, atol=1e-10)


def test_the_account_ledger_closes(trial):
    if not trial.product.ledger:
        pytest.skip("no account ledger")
    _, monthly = trial.value()
    names = ("BEGIN", "DEPOSIT", "CREDIT", "CHARGE", "WITHDRAWAL", "END")
    begin, deposit, credit, charge, withdrawal, end = (
        monthly[f"LEDGER_ACCOUNT_{n}_PP"].to_numpy() for n in names
    )
    closing = begin + deposit + credit - charge - withdrawal
    np.testing.assert_allclose(end, closing, rtol=1e-9, atol=1e-5)
    for suffix in trial.product.bases:
        total = {
            n: monthly[f"LEDGER_ACCOUNT_{n}_IN_FORCE_{suffix}"].to_numpy()
            for n in (*names, "EXITS")
        }
        closing = total["BEGIN"] + total["DEPOSIT"] + total["CREDIT"]
        closing = closing - total["CHARGE"] - total["WITHDRAWAL"] - total["EXITS"]
        np.testing.assert_allclose(total["END"], closing, rtol=1e-9, atol=1e-5)


def test_the_order_of_the_policies_changes_no_figure(trial, tmp_path):
    totals, monthly = trial.value()
    other, other_monthly = trial.value("reversed", policies=trial.policies.reverse())
    order = ["Policy_Number", STEP]
    assert_frame_equal(monthly.sort(order), other_monthly.sort(order), check_exact=True)
    agree(tmp_path, other, totals, (STEP,))


def test_two_halves_add_up_to_the_book(trial, tmp_path):
    totals, monthly = trial.value()
    halves = [
        trial.value(name, policies=trial.policies.filter(pl.int_range(pl.len()) % 2 == odd))
        for odd, name in enumerate(("even", "odd"))
    ]
    order = ["Policy_Number", STEP]
    joined = pl.concat([h[1] for h in halves]).sort(order)
    assert_frame_equal(monthly.sort(order), joined, check_exact=True)
    names = additive(totals.columns)
    parts = [h[0].select(names).fill_null(0.0) for h in halves]
    added = pl.DataFrame([totals[STEP], *((parts[0][n] + parts[1][n]).alias(n) for n in names)])
    agree(tmp_path, totals, added, (STEP,))


def test_a_book_written_twice_doubles_the_totals(trial, tmp_path):
    totals, _ = trial.value()
    number = pl.col(trial.product.number)
    copy = trial.policies.with_columns(number + "X")
    if trial.code == "UNIT_LINKED":
        pytest.skip("its funds are a second file; splitting the book covers the same statement")
    twice, _ = trial.value("twice", policies=pl.concat([trial.policies, copy]))
    names = additive(totals.columns)
    agree(tmp_path, twice, totals.select(STEP, pl.col(names) * 2), (STEP,))


def test_amounts_twice_as_large_double_the_benefits(trial, tmp_path):
    product = trial.product
    if not product.amounts:
        pytest.skip("its charges hold fixed amounts")
    columns = [c for c in product.amounts if c in trial.policies.columns]
    assert columns
    totals, _ = trial.value()
    larger, _ = trial.value("larger", policies=trial.policies.with_columns(pl.col(columns) * 2))
    names = [
        n
        for n in totals.columns
        if any(
            n.startswith("CASHFLOWS_") and f"{p}_{b}" in n
            for p in product.proportional
            for b in product.bases
        )
        and "REINS" not in n
        and "_PP" not in n
    ]
    assert len(names) >= len(product.proportional)
    lives = [n for n in totals.columns if n.startswith("DECREMENTS_")]
    agree(tmp_path, larger, totals.select(STEP, *lives, pl.col(names) * 2), (STEP,))


def test_a_longer_projection_adds_nothing(trial, tmp_path):
    totals, _ = trial.value()
    longer, _ = trial.value("longer", Projection_Term=trial.config["Projection_Term"] + 1)
    agree(tmp_path, longer.filter(pl.col(STEP) < totals.height), totals, (STEP,))
    names = [n for n in additive(totals.columns) if not any(k in n for k in GOES_ON)]
    rest = longer.filter(pl.col(STEP) >= totals.height).select(names).fill_null(0.0)
    assert rest.height == 12
    assert rest.select(pl.all().abs().max()).max_horizontal().item() <= 1e-6


def test_without_interest_a_present_value_is_a_plain_sum(trial, tmp_path):
    if trial.code in {"PARTICIPATING", "UNIT_LINKED"}:
        pytest.skip("its cash flows depend on the return")
    zero = {"interest_rates": lambda t: t.with_columns(pl.lit(0.0).alias("value"))}
    totals, _ = trial.value("zero", tables=zero)
    flows = totals[trial.product.flow].to_numpy()
    later = flows.sum() - np.cumsum(flows)
    # A policy that starts after the valuation date has no value yet; all start within a month.
    np.testing.assert_allclose(totals[trial.product.value][2:], later[2:], rtol=1e-6, atol=1e-4)


def test_a_higher_death_rate_moves_the_liability_the_right_way(trial):
    product = trial.product
    if not product.more_deaths_lower_it:
        pytest.skip("deaths can cost or save money")
    moved = {product.mortality: lambda t: t.with_columns(pl.col("value") * 1.1)}
    base, more = trial.value()[0], trial.value("deaths", tables=moved)[0]
    assert more[product.value][0] < base[product.value][0]
