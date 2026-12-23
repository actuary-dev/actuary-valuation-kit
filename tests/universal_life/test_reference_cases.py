"""Independent cases for the options, states and shocks of universal life.
`tests/reference_cases/coverage.json` says which case proves which option."""

import json
from pathlib import Path

import polars as pl
import pytest
from reference_cases.stressed import (
    EVERY,
    OTHERS,
    UP_AND_DOWN,
    WINDOW,
    WINDOW_CASES,
    agree,
    case_output,
    cases,
    in_window,
    parameter,
    stressed_basis,
)

from avk.api import run

from .conftest import CODE, Book, policy_row
from .oracle import Basis, Policy
from .test_oracle import frame_for

SHOCKS = {**UP_AND_DOWN, **OTHERS}
FIXED = pl.col("field").is_in(["fixed", "fixed_expenses"])
SHARES = pl.col("field").is_in(["of_prem", "of_sa", "claim_expenses"])
# The cost of insurance rates are the contract's own charge: a mortality shock leaves them.
TABLES = {
    "mortality": (("mortality", EVERY),),
    "lapse": (("surrender_rates_universal_life", EVERY),),
    "expense": (("expenses_universal_life", FIXED | SHARES),),
    "expense added": (("expenses_universal_life", FIXED),),
    "inflation": (parameter(CODE, "Inflation"),),
    "interest": (("interest_rates", EVERY),),
}
STATES = [
    *(policy_row(f"FREQUENCY{f}", 29, **{"Premium Frequency": f}) for f in (1, 2, 3, 4, 6, 12)),
    policy_row("INCREASING", **{"Death Benefit Option": "Increasing"}),
    policy_row("CORRIDOR", **{"Face Amount": 1000.0, "Account Value": 90000.0}),
    policy_row("FEMALE", **{"Gender": "F"}),
    policy_row("CHANNEL1", **{"Distribution Channel": 1}),
    *(policy_row(f"PATTERN{p}", 25, **{"Premium Pattern": p}) for p in (1, 2, 3)),
    policy_row("NEWBORN", **{"Age at Policy Start": 0}),
    policy_row("OLDEST", **{"Age at Policy Start": 90}),
    policy_row("CHARGED", 13),
    policy_row("CHARGEENDED", 200),
    policy_row("FLOORZERO", **{"Minimum Credited Rate": 0.0}),
    policy_row("FLOORBINDS", **{"Minimum Credited Rate": 0.05}),
    policy_row("PAIDUP", 100, **{"Premium Payment Term": 5}),
    policy_row("ISSUED", 1, **{"Account Value": 0.0}),
    policy_row("FUTURE", -1, **{"Account Value": 0.0}),
    policy_row("LASTMONTH", 239),
    *(
        policy_row(
            f"GRACE{m}", **{"Premium Pattern": 3, "Account Value": 0.0, "Grace Months Elapsed": m}
        )
        for m in (0, 1)
    ),
    policy_row("DEPLETING", 30, **{"Premium Pattern": 3, "Account Value": 300.0}),
]


def states(book: Book, grace_period: float = 2.0) -> Book:
    """The states a grace period accepts. The invented basis has no factor for payments three
    or six times a year, so the test adds one."""
    path = book.basis / "premium_frequency_factors.csv"
    known = pl.read_csv(path)
    extra = [{"frequency": f, "field": "universal_life", "value": 1 / f} for f in (3, 6)]
    pl.concat([known, pl.DataFrame(extra, schema=known.schema)]).write_csv(path)
    return book.policies([row for row in STATES if row["Grace Months Elapsed"] < grace_period])


def calculator(book: Book, basis: Path) -> pl.DataFrame:
    frame = frame_for(Policy.read_all(book.folder / "policies.csv"), Basis.read(basis))
    return frame.select(c for c in frame.columns if not c.startswith("_"))


@pytest.fixture(scope="module")
def results(demo_folder, tmp_path_factory):
    """One run of every boundary state with every shock."""
    book = Book(tmp_path_factory.mktemp("universal-life-states"), demo_folder)
    path = states(book).run_file(Cases=cases(SHOCKS))
    run(path)
    return book, Path(json.loads(path.read_text())["Output_path"])


@pytest.mark.parametrize("case", ["Base", *SHOCKS])
def test_every_state_and_shock_on_both_bases(results, case):
    book, output = results
    folder = book.folder / f"calculator-{case}"
    basis = stressed_basis(book.basis, folder / "basis", TABLES, SHOCKS.get(case, {}))
    agree(folder, case_output(output, CODE, case), calculator(book, basis))


def test_the_states_are_reached(results):
    """The book holds the states its policies are named for."""
    _, output = results
    engine = case_output(output, CODE, "Base")

    def policy(name: str) -> pl.DataFrame:
        return engine.filter(pl.col("Policy_Number") == name, pl.col("Projection_Step") > 0)

    assert policy("FLOORBINDS")["contract_floor_binds"].max() == 1
    assert policy("FLOORZERO")["contract_floor_binds"].max() == 0
    assert policy("DEPLETING")["decrements_depletion_lapses_BE"].sum() > 0
    assert policy("GRACE1")["decrements_depletion_lapses_BE"].sum() > 0
    charged = policy("CHARGED").filter(pl.col("Projection_Step") == 1)
    assert (charged["contract_surrender_value_pp"] < charged["ledger_account_end_pp"]).all()
    ended = policy("CHARGEENDED").filter(pl.col("Projection_Step") == 1)
    assert ended["contract_surrender_value_pp"][0] == ended["ledger_account_end_pp"][0]


def test_floor_switched_off_for_every_state(demo_folder, tmp_path):
    book = Book(tmp_path, demo_folder)
    states(book).parameters(crediting_floor_applies=0.0)
    engine = book.run()
    agree(tmp_path, engine, calculator(book, book.basis))


@pytest.mark.parametrize("months", [1.0, 6.0])
def test_other_grace_periods(demo_folder, tmp_path, months):
    book = Book(tmp_path, demo_folder)
    states(book, months).parameters(grace_period_months=months)
    agree(tmp_path, book.run(), calculator(book, book.basis))


def test_a_shock_limited_to_some_months(demo_folder, tmp_path):
    """Months 13 to 24 are one policy year and one attained age for this policy."""
    book = Book(tmp_path, demo_folder)
    book.policies([policy_row("WINDOW", 24, **{"Age at Policy Start": 50})])
    path = book.run_file(Cases=WINDOW_CASES)
    run(path)
    output = Path(json.loads(path.read_text())["Output_path"])
    tables = {
        **TABLES,
        "mortality": (("mortality", pl.col("age") == 53),),
        "lapse": (("surrender_rates_universal_life", pl.col("year") == 4),),
    }

    def stressed(name: str, shocks: dict[str, dict[str, float]]) -> pl.DataFrame:
        return calculator(
            book, stressed_basis(book.basis, tmp_path / name / "basis", tables, shocks)
        )

    decrements = {"mortality": {"Multiplicative": 1.5}, "lapse": {"Multiplicative": 1.5}}
    agree(
        tmp_path,
        case_output(output, CODE, "decrements in months 13 to 24"),
        stressed("decrements", decrements),
    )
    base = stressed("base", {})
    agree(
        tmp_path,
        case_output(output, CODE, "expenses in months 13 to 24"),
        in_window(base, stressed("expenses", {"expense": {"Multiplicative": 1.5}})),
    )
    # Inflation doubles from 2.5% in the window. It moves the fixed amount, not the share of
    # premiums, so compare what the fixed amount adds.
    fixed = pl.col("field") == "fixed_expenses"
    share = calculator(
        book,
        stressed_basis(
            book.basis,
            tmp_path / "share" / "basis",
            {"expense": (("expenses_universal_life", fixed),)},
            {"expense": {"Multiplicative": 0.0}},
        ),
    )
    months = (pl.col("Projection_Step") - WINDOW[0] + 1).clip(0, 12)
    columns = ["cashflows_renewal_expenses_reserving", "cashflows_be_renewal_expenses_BE"]
    prices = base.with_columns(
        (base[c] - share[c]) * (1.05 / 1.025) ** (months / 12) + share[c] for c in columns
    ).select("Policy_Number", "Projection_Step", *columns)
    agree(tmp_path, case_output(output, CODE, "inflation in months 13 to 24"), prices)
