"""Independent cases for the options, states and shocks of the immediate annuity.
`tests/reference_cases/coverage.json` says which case proves which option."""

import json
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from reference_cases.stressed import (
    EVERY,
    HALVES,
    OTHERS,
    UP_AND_DOWN,
    agree,
    case_output,
    cases,
    parameter,
    stressed_basis,
)

from avk.api import run

from .conftest import CODE, Book
from .oracle import load, present_value

LAYERS = {"reserving": "reserving", "be": "BE"}
SHOCKS = {name: s for name, s in {**UP_AND_DOWN, **OTHERS}.items() if "lapse" not in s}
TABLES = {
    "mortality": (("annuitant_mortality", EVERY),),
    "expense": (parameter(CODE, "expense_per_payment"),),
    "inflation": (parameter(CODE, "Inflation"),),
    "interest": (("interest_rates", EVERY),),
}


def issued(months: int) -> str:
    """The issue date that makes the valuation month policy month `months`."""
    month = 2025 * 12 + 12 - months
    return f"{month // 12:04d}-{month % 12 + 1:02d}-01"


def states() -> list[dict[str, Any]]:
    dead = {"Annuitant Status": "Deceased"}
    rows: list[dict[str, Any]] = []
    for timing in ("Arrears", "Advance"):
        timed = [
            {},
            {"Gender": "F"},
            {"Gender": "Male"},
            {"Gender": "Female"},
            {"Age at Policy Start": 0},
            {"Age at Policy Start": 109},
            {"Age at Policy Start": 100, "Policy Start Date": issued(119)},
            {"Guarantee Period (Months)": 60, "Policy Start Date": issued(24)},
            {"Guarantee Period (Months)": 60, "Policy Start Date": issued(59)},
            {"Guarantee Period (Months)": 60, "Policy Start Date": issued(60)},
            {"Guarantee Period (Months)": 60, "Policy Start Date": issued(61)},
            {"Guarantee Period (Months)": 240, "Age at Policy Start": 100},
            {**dead, "Guarantee Period (Months)": 60, "Policy Start Date": issued(24)},
            {**dead, "Guarantee Period (Months)": 60, "Policy Start Date": issued(59)},
        ]
        rows += [{**row, "Payment Timing": timing} for row in timed]
    return rows


Result = tuple[Book, Path, Path]


def completed(folder: Path, shocks: Any, **parameters: float) -> Result:
    """One run of every boundary state, with its run file and output folder."""
    book = Book(folder).policies(states()).parameters(**parameters)
    curves = book.basis / "interest_rates.csv"
    known = pl.read_csv(curves)
    last = known.filter(pl.col("year") == pl.col("year").max())
    # A life insured from birth is paid for up to 115 years.
    longer = [last.with_columns(pl.lit(y).alias("year")) for y in range(last["year"][0] + 1, 116)]
    pl.concat([known, *longer], how="vertical_relaxed").write_csv(curves)
    path = book.run_file("states", Projection_Term=115, Cases=cases(shocks))
    run(path)
    return book, path, Path(json.loads(path.read_text())["Output_path"])


@pytest.fixture(scope="module")
def results(tmp_path_factory) -> Result:
    return completed(tmp_path_factory.mktemp("immediate-annuity-states"), SHOCKS)


@pytest.mark.parametrize("case", ["Base", *SHOCKS])
def test_every_state_and_shock_on_both_bases(results, case):
    reconcile(results, case)


def test_other_parameter_values(tmp_path):
    """Every product parameter, set away from the invented basis."""
    values = {
        "Inflation": 0.04,
        "expense_per_payment": 4.0,
        "annuity_terminal_age": 112.0,
        "prudent_margin_mortality": 0.1,
        "prudent_margin_expense": 0.25,
    }
    reconcile(completed(tmp_path, {}, **values), "Base")


def reconcile(result: Result, case: str, shocks: Any = None, tables_by_risk: Any = TABLES) -> None:
    """The reserve of each policy (base run) and of the book against the calculator."""
    book, path, output = result
    folder = book.folder / f"calculator-{case}"
    basis = stressed_basis(
        book.basis, folder / "basis", tables_by_risk, shocks or SHOCKS.get(case, {})
    )
    cfg = json.loads(path.read_text())
    for location in cfg["Inputs"]["Replace"].values():
        if "Path" in location and Path(location["Path"]).parent.name == "basis":
            location["Path"] = str(basis / Path(location["Path"]).name)
    stressed = folder / "calculator.json"
    stressed.write_text(json.dumps(cfg))
    _, policies, tables = load(stressed)
    columns = {f"CASHFLOWS_RESERVE_{layer}".upper(): name for name, layer in LAYERS.items()}
    golden = pl.DataFrame(
        [
            {
                "Policy_Number": policy.number,
                **{c: present_value(policy, tables, name) for c, name in columns.items()},
            }
            for policy in policies
        ]
    )
    if case == "Base":
        agree(folder, case_output(output, CODE, case, "seriatim_output"), golden)
        assert (golden.select(*columns) > 0).to_numpy().all()
    book_reserve = golden.select(pl.lit(0).alias("Projection_Step"), *(pl.sum(c) for c in columns))
    aggregate = pl.read_csv(next(output.rglob(f"{CODE}_{case}_aggregate_output.csv")))
    agree(folder, aggregate.filter(pl.col("Projection_Step") == 0), book_reserve)


def test_a_shock_limited_to_some_months(tmp_path):
    """Months 13 to 24 are one attained age and one curve year for this policy, so the same
    change can be made to one row of each table."""
    book = Book(tmp_path).policies([{"Policy Start Date": issued(24)}])
    kept = ("mortality", "interest")
    windows: list[Any] = [
        {
            "Name": f"{risk} in months 13 to 24",
            "Shocks": {
                risk: {"Multiplicative": 1.5, "Start_Month": 13, "End_Month": 24},
            },
        }
        for risk in kept
    ]
    halves = {"Name": "mortality in two windows", "Shocks": {"mortality": HALVES}}
    path = book.run_file("window", Cases=[*windows, halves])
    run(path)
    result = (book, path, Path(json.loads(path.read_text())["Output_path"]))
    tables = {
        "mortality": (("annuitant_mortality", pl.col("age") == 68),),
        "interest": (("interest_rates", pl.col("year") == 2),),
    }
    for risk in kept:
        shocks = {risk: {"Multiplicative": 1.5}}
        reconcile(result, f"{risk} in months 13 to 24", shocks, tables)
    reconcile(result, "mortality in two windows", {"mortality": {"Multiplicative": 1.5}}, tables)
