"""The United States annuities against the second calculation, on contracts chosen for the corners
of each formula."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest

from avk.api import InputError, check, run
from avk.products.us_annuity.preparation import rate_letter
from tests.us import second_annuity as second
from tests.us.annuity_engine import (
    FIXED,
    INCOME,
    MONTHLY,
    assumptions,
    completed_months,
    contract,
    start_for,
    value_of_outgo,
)
from tests.us.engine import Tables
from tests.us.test_us_life import Book

# New money earns more, then less, than the contracts, so surrenders rise and fall with it.
NEW_MONEY = (0.04, 0.09, 0.02, 0.07, 0.12, 0.03, 0.055, 0.01)
STEPS = (1, 2, 11, 12, 13, 40, 41, 100, 280)


def fixed_row(number: int, **changes: Any) -> dict[str, Any]:
    return {
        "Policy Number": f"F{number}",
        "Policy Start Date": start_for(20),
        "Age at Policy Start": 60,
        "Gender": "M",
        "Distribution Channel": 0,
        "Account Value": 100000.0,
        "Credited Rate": 0.045,
        "Minimum Rate": 0.01,
        "Guarantee Period (Years)": 5,
        "Contract Period (Years)": 35,
    } | changes


def income_row(number: int, **changes: Any) -> dict[str, Any]:
    return {
        "Policy Number": f"I{number}",
        "Policy Start Date": start_for(20),
        "Age at Policy Start": 68,
        "Gender": "F",
        "Single Premium": 100000.0,
        "Monthly Income": 550.0,
        "Guarantee Period (Months)": 120,
        "Payment Timing": "Arrears",
        "Annuitant Status": "Alive",
    } | changes


FIXED_CASES: tuple[dict[str, Any], ...] = (
    {},
    {"Policy Start Date": start_for(1)},
    {"Policy Start Date": start_for(12), "Gender": "F"},
    {"Policy Start Date": start_for(59)},
    {"Policy Start Date": start_for(60)},  # the guarantee ends on the valuation date
    {"Policy Start Date": start_for(61), "Credited Rate": 0.03},
    {"Policy Start Date": start_for(75), "Credited Rate": 0.06},  # a declared rate, mid-year
    {"Guarantee Period (Years)": 3, "Distribution Channel": 1},
    {"Guarantee Period (Years)": 10, "Credited Rate": 0.065},  # waiting beats surrender
    {"Contract Period (Years)": 5},  # the contract ends with the guarantee
    {"Contract Period (Years)": 5, "Policy Start Date": start_for(59)},  # one month left
    {"Credited Rate": 0.01},  # the guaranteed minimum
    {"Minimum Rate": 0.04},  # the minimum counts when rates fall
    {"Age at Policy Start": 88, "Contract Period (Years)": 12},
)
INCOME_CASES: tuple[dict[str, Any], ...] = (
    {},
    {"Payment Timing": "Advance"},
    {"Policy Start Date": start_for(1), "Guarantee Period (Months)": 0},
    {"Policy Start Date": start_for(1), "Payment Timing": "Advance"},
    {"Policy Start Date": start_for(119)},  # one guaranteed payment left
    {"Policy Start Date": start_for(120), "Payment Timing": "Advance"},
    {"Annuitant Status": "Deceased"},
    {"Annuitant Status": "Deceased", "Policy Start Date": start_for(119)},
    {"Guarantee Period (Months)": 240, "Age at Policy Start": 85, "Gender": "M"},
    {"Guarantee Period (Months)": 60, "Age at Policy Start": 82},
    {"Guarantee Period (Months)": 66, "Age at Policy Start": 82},  # half a year counts as one
    {"Guarantee Period (Months)": 0, "Age at Policy Start": 92, "Gender": "M"},
    # On both sides of the limits of age and guarantee that decide the valuation rate.
    {"Guarantee Period (Months)": 60, "Age at Policy Start": 90},
    {"Guarantee Period (Months)": 66, "Age at Policy Start": 90},
    {"Guarantee Period (Months)": 60, "Age at Policy Start": 89},
    {"Guarantee Period (Months)": 126, "Age at Policy Start": 80},
    {"Guarantee Period (Months)": 120, "Age at Policy Start": 80},
    {"Guarantee Period (Months)": 186, "Age at Policy Start": 70},
    {"Guarantee Period (Months)": 180, "Age at Policy Start": 70},
    {"Age at Policy Start": 107, "Guarantee Period (Months)": 60},  # past the terminal age
    {"Age at Policy Start": 109, "Guarantee Period (Months)": 0, "Policy Start Date": start_for(5)},
)
PRODUCTS = pytest.mark.parametrize(
    ("code", "row", "cases"),
    [(FIXED, fixed_row, FIXED_CASES), (INCOME, income_row, INCOME_CASES)],
    ids=[FIXED, INCOME],
)


@pytest.fixture
def books(tmp_path: Path) -> Any:
    return lambda code: Book(tmp_path / code, code)


def move_new_money(book: Book) -> None:
    path = book.folder / "basis" / "interest_rates.csv"
    frame = pl.read_csv(path)
    rates = [NEW_MONEY[(year - 1) % len(NEW_MONEY)] for year in frame["year"]]
    chosen = pl.when(pl.col("field") == "roi").then(pl.Series(rates)).otherwise(pl.col("value"))
    frame.with_columns(chosen.alias("value")).write_csv(path)


@PRODUCTS
def test_annuity_matches_the_second_calculation(books: Any, code: str, row: Any, cases: Any):
    """Contracts and every cashflow in each month, the value of all outgo at the valuation date and
    the formula reserve at the valuation date and later, on both bases."""
    rows = [row(number, **changes) for number, changes in enumerate(cases)]
    book = books(code).set(rows)
    move_new_money(book)
    output = book.run()
    tables = Tables(book.folder)
    monthly = output["output"].partition_by("Policy_Number", as_dict=True)
    opening = output["seriatim_output"]
    project: Any = second.project_fixed if code == FIXED else second.project_income
    for number, policy in enumerate(rows):
        frame = monthly[(policy["Policy Number"],)].sort("Projection_Step")
        months, one = frame.height - 1, contract(policy)
        for basis in ("reserving", "be"):
            own = assumptions(tables, code, policy, basis, months)
            expected = project(one, own, months)
            layer = basis.upper()
            for name, listed in MONTHLY[code].items():
                scale = 1.0
                if name.startswith("CASHFLOWS"):
                    scale = policy.get("Account Value", policy.get("Single Premium"))
                np.testing.assert_allclose(
                    frame[f"{name}_{layer}"].to_numpy()[1:],
                    getattr(expected, listed),
                    rtol=1e-9,
                    atol=1e-10 * scale,
                    err_msg=f"{policy} {basis} {name}",
                )
            assert opening[f"CASHFLOWS_RESERVE_{layer}"][number] == pytest.approx(
                value_of_outgo(tables, expected, basis), rel=1e-6, abs=1e-5
            ), (policy, basis)
            for step in (0, *STEPS):
                found = frame[f"CASHFLOWS_FORMULA_RESERVE_{layer}"][step]
                assert found == pytest.approx(
                    formula_reserve(one, own, expected, step), rel=1e-6, abs=1e-5
                ), (policy, basis, step)
        assert opening["FORMULA_RESERVE"][number] == frame["CASHFLOWS_FORMULA_RESERVE_RESERVING"][0]


# Each named case, and the same change in the assumptions of the second calculation.
SHOCKED: dict[str, tuple[dict[str, Any], Any]] = {
    "deaths": (
        {"mortality": {"Additive": 0.0004, "Multiplicative": 0.8}},
        lambda a: {"own_mortality": lambda age: min(0.8 * (a.own_mortality(age) + 0.0004), 1.0)},
    ),
    "expenses": (
        {"expense": {"Multiplicative": 1.1}, "inflation": {"Additive": 0.01}},
        lambda a: {
            "maintenance_expense": 1.1 * a.maintenance_expense,
            "expense_per_payment": 1.1 * a.expense_per_payment,
            "inflation": a.inflation + 0.01,
        },
    ),
    "fewer": ({"lapse": {"Multiplicative": 0.5}}, lambda a: {"factor": 0.5}),
    "limited": (
        {"lapse": {"Multiplicative": 0.5, "Maximum_Decrease": 0.004}},
        lambda a: {"factor": 0.5, "largest_decrease": 0.004},
    ),
}


@PRODUCTS
def test_a_named_case_matches_the_second_projection(books: Any, code: str, row: Any, cases: Any):
    """Every cashflow of the book on both bases, in each case."""
    rows = [row(number, **changes) for number, changes in enumerate(cases)]
    book = books(code).set(rows)
    move_new_money(book)
    chosen = {n: s for n, s in SHOCKED.items() if code == FIXED or "lapse" not in s[0]}
    config = json.loads(book.file.read_text())
    config["Cases"] = [{"Name": name, "Shocks": shocks} for name, (shocks, _) in chosen.items()]
    book.file.write_text(json.dumps(config))
    run(book.file)
    tables = Tables(book.folder)
    project: Any = second.project_fixed if code == FIXED else second.project_income
    for name, (_, changed) in chosen.items():
        [path] = (book.folder / "output" / "valuation").rglob(f"*_{name}_aggregate_output.csv")
        frame = pl.read_csv(path, infer_schema_length=None).sort("Projection_Step")
        months = frame.height - 1
        for basis in ("reserving", "be"):
            alone = []
            for policy in rows:
                own = assumptions(tables, code, policy, basis, months)
                alone.append(project(contract(policy), replace(own, **changed(own)), months))
            for column, listed in MONTHLY[code].items():
                scale = len(rows) * (1e5 if column.startswith("CASHFLOWS") else 1.0)
                np.testing.assert_allclose(
                    frame[f"{column}_{basis.upper()}"].to_numpy()[1:],
                    np.sum([getattr(one, listed) for one in alone], axis=0),
                    rtol=1e-9,
                    atol=1e-10 * scale,
                    err_msg=f"{name} {basis} {column}",
                )


def formula_reserve(one: Any, own: Any, expected: second.Projection, step: int) -> float:
    if isinstance(one, second.IncomeAnnuity):
        states = (expected.living_end, expected.guarantee_only_end)
        return second.formula_reserve_income(
            one, own, step, *((s[step - 1] for s in states) if step else ())
        )
    if step == 0:
        return second.formula_reserve_fixed(one, own)
    lists = (expected.account, expected.credited_rate, expected.contracts_end)
    return second.formula_reserve_fixed(one, own, step, *(values[step - 1] for values in lists))


def test_credited_rate_follows_the_market_after_the_guarantee(books: Any):
    """4.5% to month 60, then new money less 1.5% at each anniversary and never below 1%."""
    book = books(FIXED).set([fixed_row(0)])
    move_new_money(book)
    frame = book.run()["output"].sort("Projection_Step")
    rates = dict(zip(frame["Projection_Step"], frame["CREDITED_RATE"], strict=True))
    # Policy month 61 is month 41 of the projection, in its fourth year: 7% less 1.5%.
    assert rates[40] == pytest.approx(0.045, rel=1e-12)
    assert rates[41] == rates[52] == pytest.approx(0.055, rel=1e-12)
    assert rates[53] == pytest.approx(0.105, rel=1e-12)  # year 5: 12% less 1.5%
    assert rates[89] == pytest.approx(0.01, rel=1e-12)  # year 8: 1% less 1.5%, so the minimum


@pytest.mark.parametrize("age", [69, 70, 79, 80, 89, 90])
def test_rate_letters(age: int):
    for months in (0, 60, 65, 66, 120, 125, 126, 180, 185, 186, 240):
        letter = "ABCD"[int(rate_letter(months, age))]
        assert letter == second.valuation_letter(months, age), (months, age)


@pytest.mark.parametrize(
    ("code", "changes", "message"),
    [
        (FIXED, {"Policy Start Date": "2027-01-01"}, "after the valuation date"),
        (FIXED, {"Policy Start Date": "2029-01-01"}, "needs the reserve under VM-22"),
        (INCOME, {"Policy Start Date": "2029-01-01"}, "needs the reserve under VM-22"),
        (FIXED, {"Contract Period (Years)": 1}, "exceeds"),
        (FIXED, {"Contract Period (Years)": 5, "Policy Start Date": start_for(60)}, "has ended"),
        (FIXED, {"Credited Rate": 0.005}, "below"),
        (FIXED, {"Guarantee Period (Years)": 4}, "guarantee"),
        (FIXED, {"Policy Start Date": "2004-05-01"}, "no rate for the year of issue"),
        (FIXED, {"Distribution Channel": 9}, "channel not in"),
        (INCOME, {"Policy Start Date": "2004-05-01"}, "no rate for the year of issue"),
    ],
)
def test_contracts_outside_the_rules_are_refused(
    books: Any, code: str, changes: dict[str, Any], message: str
):
    row: Any = fixed_row if code == FIXED else income_row
    book = books(code).set([row(0), row(1, **changes)])
    assert completed_months(row(0)) == 20
    with pytest.raises(InputError, match=message):
        check(book.file)


@pytest.mark.parametrize(
    ("code", "table", "field", "number", "message"),
    [
        (INCOME, "product_parameters", "expense_per_payment", -1.0, "expense_per_payment is -1"),
        (FIXED, "product_parameters", "Inflation", -1.0, "Inflation is -1"),
        (FIXED, "product_parameters", "surrender_rate_maximum", 1.1, "from 0 to 1"),
        (INCOME, "us_annuity_mortality_improvement", "male", 1.0, "must be below 1"),
    ],
)
def test_a_basis_that_no_formula_can_use_is_refused(
    books: Any, code: str, table: str, field: str, number: float, message: str
):
    book = books(code)
    path = book.folder / "basis" / f"{table}.csv"
    frame = pl.read_csv(path)
    chosen = pl.when(pl.any_horizontal(pl.col(pl.String) == field)).then(number)
    frame.with_columns(chosen.otherwise(pl.col("value")).alias("value")).write_csv(path)
    with pytest.raises(Exception, match=message):
        check(book.file)


@pytest.mark.parametrize(
    ("code", "column"),
    [(FIXED, "Contract Period (Years)"), (INCOME, "Guarantee Period (Months)")],
)
def test_a_short_projection_names_the_column_that_decides_its_end(
    books: Any, code: str, column: str
):
    book = books(code)
    config = json.loads(book.file.read_text()) | {"Projection_Term": 5}
    book.file.write_text(json.dumps(config))
    with pytest.raises(InputError) as refused:
        check(book.file)
    assert {finding.column for finding in refused.value.findings} == {column}
