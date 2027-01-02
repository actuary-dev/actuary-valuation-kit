"""United States level term and whole life: the engine against the second calculation."""

import json
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest

from avk.api import InputError, check, run
from avk.demo.generate import generate
from avk.products.us_life import issue, rates
from tests.us import second_calculation as second
from tests.us.engine import (
    MONTHLY,
    VALUATION,
    Tables,
    differences,
    months_in_force,
    projected,
    value,
)

# Projected months to compare, across anniversaries and the end of a level period.
STEPS = (1, 2, 6, 11, 12, 13, 59, 120, 241, 372)


def start_for(duration: int) -> str:
    month = VALUATION.year * 12 + VALUATION.month - duration
    return f"{month // 12:04d}-{month % 12 + 1:02d}-01"


def term_row(number: int, **changes: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "Policy Number": f"T{number}",
        "Policy Start Date": start_for(20),
        "Age at Policy Start": 40,
        "Gender": "M",
        "Smoking Status": "NS",
        "Mortality Rating": 1.0,
        "Sum Assured": 500000.0,
        "Premium Frequency": 12,
        "Distribution Channel": 0,
        "Policy Term (Years)": 55,
        "Level Period (Years)": 20,
        "Premium Payment Term": 55,
        "Premium Amount": 900.0,
        "Policy Fee": 60.0,
    }
    return row | changes


def life_row(number: int, **changes: Any) -> dict[str, Any]:
    row = term_row(number)
    for column in ("Level Period (Years)", "Policy Fee"):
        del row[column]
    row |= {"Policy Term (Years)": 81, "Premium Payment Term": 81, "Premium Amount": 7000.0}
    return row | changes


# The corners of each formula, by what they show.
TERM_CASES = (
    {},
    {"Policy Start Date": start_for(1)},
    {"Policy Start Date": start_for(12)},
    {"Policy Start Date": start_for(72), "Premium Frequency": 1},
    {"Premium Frequency": 2},
    {"Premium Amount": 9000.0},  # no jump: 70% lapse at the end of the level period
    {"Premium Amount": 90.0},  # the 135% limit of the renewal net premium
    {"Mortality Rating": 4.0, "Smoking Status": "S"},
    {"Policy Term (Years)": 20, "Premium Payment Term": 20},  # no years after the level period
    {"Age at Policy Start": 60, "Policy Term (Years)": 60, "Premium Payment Term": 60},
    {"Level Period (Years)": 30, "Gender": "F"},
    # Above both floors at the valuation date: old, with no years after the level period.
    {
        "Age at Policy Start": 60,
        "Policy Start Date": start_for(72),
        "Policy Term (Years)": 20,
        "Premium Payment Term": 20,
    },
    {"Level Period (Years)": 10, "Policy Term (Years)": 11, "Premium Payment Term": 11},
)
LIFE_CASES = (
    {},
    {"Policy Start Date": start_for(1)},
    {"Policy Start Date": start_for(12), "Gender": "F"},
    {"Premium Payment Term": 1, "Premium Frequency": 1},
    {"Premium Payment Term": 2},
    {"Premium Payment Term": 10, "Premium Frequency": 4, "Policy Start Date": start_for(72)},
    {"Premium Payment Term": 20, "Smoking Status": "S"},
    {"Mortality Rating": 5.0},
    {"Age at Policy Start": 26, "Policy Term (Years)": 95, "Premium Payment Term": 95},
    {"Age at Policy Start": 100, "Policy Term (Years)": 21, "Premium Payment Term": 21},
)


class Book:
    """A run folder on the demo basis with a chosen book."""

    def __init__(self, folder: Path, code: str) -> None:
        self.folder, self.code = folder, code
        self.file = generate(folder, code, 40, 209)

    def set(self, rows: list[dict[str, Any]]) -> "Book":
        pl.DataFrame(rows).write_csv(self.folder / "policies.csv")
        return self

    def run(self, **settings: Any) -> dict[str, pl.DataFrame]:
        config = json.loads(self.file.read_text()) | {"Output_seriatim_cf_flag": 1} | settings
        self.file.write_text(json.dumps(config))
        run(self.file)
        return {
            path.stem.removeprefix(f"{self.code}_Base_"): pl.read_csv(
                path, infer_schema_length=None
            )
            for path in (self.folder / "output" / "valuation").glob("*.csv")
        }


@pytest.fixture
def books(tmp_path: Path) -> Any:
    return lambda code: Book(tmp_path / code, code)


@pytest.mark.parametrize(
    ("code", "row", "cases"),
    [("US_TERM", term_row, TERM_CASES), ("US_WHOLE_LIFE", life_row, LIFE_CASES)],
)
def test_reserve_matches_the_second_calculation(books: Any, code: str, row: Any, cases: Any):
    """Each corner case at the valuation date and in later projected months."""
    rows = [row(number, **changes) for number, changes in enumerate(cases)]
    book = books(code).set(rows)
    output = book.run()
    assert differences(book.folder, output["seriatim_output"]) == []

    tables = Tables(book.folder)
    monthly = output["output"].rows_by_key(["Policy_Number", "Projection_Step"], named=True)
    for policy in rows:
        elapsed = months_in_force(policy["Policy Start Date"])
        for step in STEPS:
            month = elapsed + step
            [engine] = monthly[policy["Policy Number"], step]
            inside = month <= policy["Policy Term (Years)"] * 12
            expected = value(tables, policy, month).npr if inside else 0.0
            found = engine["NET_PREMIUM_RESERVE_PP"]
            assert found == pytest.approx(expected, rel=1e-6, abs=1e-5), (policy, step)


@pytest.mark.parametrize(
    ("code", "row", "cases"),
    [("US_TERM", term_row, TERM_CASES), ("US_WHOLE_LIFE", life_row, LIFE_CASES)],
)
def test_projection_matches_the_second_projection(books: Any, code: str, row: Any, cases: Any):
    """Lives, each cashflow in every month and the opening gross reserve, on both bases, with
    expenses that depend on the premium."""
    rows = [row(number, **changes) for number, changes in enumerate(cases)]
    book = books(code).set(rows)
    path = book.folder / "basis" / f"expenses_{code.lower()}.csv"
    share = pl.when(pl.col("field") == "of_prem").then(0.03).otherwise(pl.col("value"))
    pl.read_csv(path).with_columns(share.alias("value")).write_csv(path)
    output = book.run()

    tables = Tables(book.folder)
    monthly = output["output"].partition_by("Policy_Number", as_dict=True)
    opening = output["seriatim_output"]
    for number, policy in enumerate(rows):
        frame = monthly[(policy["Policy Number"],)].sort("Projection_Step")
        for basis in ("reserving", "be"):
            expected = projected(tables, policy, basis)
            for name, listed in MONTHLY.items():
                values = getattr(expected, listed)
                found = frame[f"{name}_{basis.upper()}"].to_numpy()[1:]
                scale = policy["Sum Assured"] if name.startswith("CASHFLOWS") else 1.0
                exact = {"rtol": 1e-9, "atol": 1e-10 * scale}
                np.testing.assert_allclose(found[: len(values)], values, **exact, err_msg=name)
                assert not found[len(values) :].any()
            assert opening[f"OPENING_GROSS_RESERVE_{basis.upper()}"][number] == pytest.approx(
                expected.opening_reserve, rel=1e-6, abs=1e-5
            ), (policy, basis)


# Each case of a run file and what it changes in the second projection.
SHOCKED: dict[str, tuple[dict[str, Any], Any]] = {
    "deaths": (
        {"mortality": {"Additive": 0.0004, "Multiplicative": 1.2}},
        lambda a: {"mortality": lambda age: min((a.mortality(age) + 0.0004) * 1.2, 1.0)},
    ),
    "lapses": (
        {"lapse": {"Multiplicative": 0.7}},
        lambda a: {"lapse": lambda year: 0.7 * a.lapse(year)},
    ),
    "expenses": (
        {"expense": {"Multiplicative": 1.1}, "inflation": {"Additive": 0.01}},
        lambda a: {
            "initial_fixed": 1.1 * a.initial_fixed,
            "initial_premium_share": 1.1 * a.initial_premium_share,
            "initial_sum_assured_share": 1.1 * a.initial_sum_assured_share,
            "renewal_fixed": 1.1 * a.renewal_fixed,
            "renewal_premium_share": 1.1 * a.renewal_premium_share,
            "claim_expense_share": 1.1 * a.claim_expense_share,
            "inflation": a.inflation + 0.01,
        },
    ),
    "interest": (
        {"interest": {"Additive": -0.005}},
        lambda a: {
            "roi": lambda year: a.roi(year) - 0.005,
            "vroi": lambda year: a.vroi(year) - 0.005,
        },
    ),
}


@pytest.mark.parametrize(
    ("code", "row", "cases"),
    [("US_TERM", term_row, TERM_CASES), ("US_WHOLE_LIFE", life_row, LIFE_CASES)],
)
def test_a_named_case_matches_the_second_projection(books: Any, code: str, row: Any, cases: Any):
    """Every cashflow and the opening value of the book, on both bases, in each case."""
    rows = [row(number, **changes) for number, changes in enumerate(cases)]
    book = books(code).set(rows)
    named = [{"Name": name, "Shocks": shocks} for name, (shocks, _) in SHOCKED.items()]
    config = json.loads(book.file.read_text()) | {"Cases": named}
    book.file.write_text(json.dumps(config))
    run(book.file)
    tables, amount = Tables(book.folder), sum(policy["Sum Assured"] for policy in rows)
    for name, (_, changed) in SHOCKED.items():
        [path] = (book.folder / "output" / "valuation").rglob(f"*_{name}_aggregate_output.csv")
        frame = pl.read_csv(path, infer_schema_length=None).sort("Projection_Step")
        for basis in ("reserving", "be"):
            alone = [projected(tables, policy, basis, changed) for policy in rows]
            for column, listed in MONTHLY.items():
                expected = np.zeros(frame.height - 1)
                for one in alone:
                    values = getattr(one, listed)
                    expected[: len(values)] += values
                found = frame[f"{column}_{basis.upper()}"].to_numpy()[1:]
                scale = amount if column.startswith("CASHFLOWS") else len(rows)
                np.testing.assert_allclose(
                    found, expected, rtol=1e-9, atol=1e-10 * scale, err_msg=f"{name} {column}"
                )
            value_today = frame[f"CASHFLOWS_GROSS_PREMIUM_VALUE_{basis.upper()}"][0]
            assert value_today == pytest.approx(
                sum(one.opening_value for one in alone), rel=1e-6, abs=1e-5
            ), (name, basis)


def test_cases_reach_the_corners_they_name(books: Any):
    """The renewal limit, both level-end lapses and each floor decide a figure in some case."""
    book = books("US_TERM")
    tables = Tables(book.folder)
    results = [
        value(tables, row, months_in_force(row["Policy Start Date"]))
        for row in (term_row(number, **changes) for number, changes in enumerate(TERM_CASES))
    ]
    assert any(0 < r.ratio_renewal < r.ratio_level for r in results)
    assert any(r.ratio_renewal == r.ratio_level for r in results)
    assert any(r.npr == r.cost_of_insurance_floor > 0 for r in results)
    assert any(r.npr == r.reserve_before_floors > 0 for r in results)


def test_whole_life_cases_stand_on_both_sides_of_the_19_payment_limit(books: Any):
    """Without the limit the whole first-year cost is spread over the later premiums, so the
    reserve after one year is zero. The limit leaves a reserve."""
    book = books("US_WHOLE_LIFE")
    tables = Tables(book.folder)
    after_one_year = {
        row["Premium Payment Term"]: value(tables, row, 12).terminal[1]
        for row in (life_row(number, **changes) for number, changes in enumerate(LIFE_CASES))
        if row["Age at Policy Start"] == 40 and row["Premium Payment Term"] > 1
    }
    assert after_one_year[2] > 1000 and after_one_year[10] > 1000
    # Twenty payments are the first year and the 19-payment policy itself: exactly at the limit.
    assert after_one_year[20] == pytest.approx(0, abs=1e-5)
    assert after_one_year[81] == pytest.approx(0, abs=1e-5)


def test_statutory_rates():
    """The example of the method page, and agreement with the second calculation on a grid."""
    assert rates.statutory_rate(0.05, 0.045, 30) == pytest.approx(0.035, abs=1e-15)
    assert float(rates.term_rate(0.035)) == pytest.approx(0.045, abs=1e-15)
    for guarantee in (10, 20, 30):
        for low in range(200, 1200, 7):
            for gap in (0, 25, 180):
                averages = (low / 10000, (low + gap) / 10000)
                ours = rates.statutory_rate(*averages, guarantee)
                theirs = second.statutory_rate(*averages, guarantee)
                assert ours == pytest.approx(theirs, abs=1e-12)
                assert float(rates.term_rate(ours)) == pytest.approx(
                    second.term_rate(theirs), abs=1e-12
                )
                assert float(rates.cash_value_rate(ours, 0.02)) == pytest.approx(
                    second.nonforfeiture_rate(theirs, 0.02), abs=1e-12
                )
    # Just beside a tie is not a tie.
    assert rates.statutory_rate(0.0425, 0.05, 10) == pytest.approx(0.035, abs=1e-15)
    assert rates.statutory_rate(0.04250000000001, 0.05, 10) == pytest.approx(0.0375, abs=1e-15)
    assert float(rates.term_rate(0.03499999999999)) == pytest.approx(0.0425, abs=1e-15)


def test_an_increase_of_exactly_400_percent_lapses_at_80_percent():
    """The first renewal premium is 4.402 per 1,000 of 100,000 and a fee of 60: 500.20."""
    level = np.array([100.04, 100.05])
    renewal = np.array([4.402 * 100000 / 1000 + 60] * 2)
    assert issue.level_end_lapse(level, renewal).tolist() == [0.8, 0.7]


def test_the_renewal_premium_counts_when_nobody_is_left_to_pay_it():
    """All insured die in year 10 of an 11-year term, so the renewal years are worth nothing at
    issue: no limit applies, and both periods have the same share."""
    one = np.ones(1)
    level, renewal = issue.level_term_ratios(
        term=np.array([11]),
        level=np.array([10]),
        amount=100000 * one,
        premium=lambda year: np.where(np.asarray(year) > 10, 5000.0, 1000.0) * one,
        rate=lambda year: np.where(np.asarray(year) > 9, 1.0, 0.0) * one,
        level_end=0.8 * one,
        interest=0.045 * one,
    )
    assert level[0] == renewal[0] == pytest.approx(7.314056036, rel=1e-9)


def test_values_that_would_be_undefined_are_refused(books: Any):
    """A valuation rate of zero, a certain death in the first year and a negative factor."""
    book = books("US_TERM").set([term_row(0), term_row(1, **{"Policy Start Date": "2024-05-01"})])
    changes = (
        ("invented_us_valuation_rates", pl.lit(0.0), "rate of 0 or less for 2 policies"),
        ("invented_us_valuation_mortality", pl.lit(1.0), "nobody is left to pay"),
        ("level_end_mortality_us_term", pl.lit(-1.0), "must be 0 or more"),
    )
    for name, value_, message in changes:
        path = book.folder / "basis" / f"{name}.csv"
        before = path.read_bytes()
        pl.read_csv(path).with_columns(value_.alias("value")).write_csv(path)
        with pytest.raises(Exception, match=message):
            check(book.file)
        path.write_bytes(before)


@pytest.mark.parametrize(
    ("code", "changes", "message"),
    [
        ("US_TERM", {"Policy Start Date": "2019-12-01"}, "on or after 2020-01-01"),
        ("US_TERM", {"Level Period (Years)": 5}, "at least 6"),
        ("US_TERM", {"Level Period (Years)": 15}, "level period not in"),
        ("US_TERM", {"Premium Payment Term": 20}, "must equal"),
        ("US_TERM", {"Sum Assured": 0}, "above 0"),
        ("US_TERM", {"Premium Frequency": 5}, "instalments a year"),
        ("US_WHOLE_LIFE", {"Policy Term (Years)": 80}, "ends at age 121"),
        ("US_WHOLE_LIFE", {"Premium Payment Term": 82}, "exceeds"),
    ],
)
def test_a_policy_outside_the_method_is_refused(
    books: Any, code: str, changes: dict[str, Any], message: str
):
    row = term_row if code == "US_TERM" else life_row
    with pytest.raises(InputError, match=message):
        check(books(code).set([row(0), row(1, **changes)]).file)


@pytest.mark.parametrize("code", ["US_TERM", "US_WHOLE_LIFE"])
def test_a_projection_that_ends_before_the_cover_is_refused(books: Any, code: str):
    book = books(code)
    config = json.loads(book.file.read_text()) | {"Projection_Term": 30}
    book.file.write_text(json.dumps(config))
    with pytest.raises(InputError, match="ends before the maturity"):
        check(book.file)


def test_a_year_of_issue_without_a_published_rate_is_refused(books: Any):
    book = books("US_TERM")
    path = book.folder / "basis" / "invented_us_valuation_rates.csv"
    pl.read_csv(path).filter(pl.col("year") > 2020).write_csv(path)
    with pytest.raises(InputError, match="no rate for the year of issue"):
        check(book.set([term_row(0, **{"Policy Start Date": "2020-06-01"})]).file)
