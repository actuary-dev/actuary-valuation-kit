"""Faults the independent calculator found, each in its smallest case.

Every test states the right behaviour. A test of an open fault is expected to fail until the
fault is mended. Those marks are strict, so a repair turns them into failures that ask for the
mark to be removed.
"""

from pathlib import Path

import polars as pl
import pytest

from avk.api import check, run
from avk.products.term.validation import UNREAD
from avk.runtime.errors import InputError

from . import term
from .book import CODES, MONTHS, OPENING, Book, agree
from .test_general_measurement import FLOWS, KEYS


@pytest.mark.parametrize(
    "frequency",
    [1, 12],
)
def test_premium_share_of_renewal_expense_follows_the_policy_year(tmp_path, frequency):
    book = Book(tmp_path, "TERM", 4)
    path = tmp_path / "policies.csv"
    pl.read_csv(path).with_columns(pl.lit(frequency).alias("Premium Frequency")).write_csv(path)
    book.premium_share(lambda year: 0.01 * min(year, 5))
    config = book.config("measurement")
    config["IFRS17"]["Current_Curve"] = "reference_forward"
    run(book.write("measurement", config), diagnostics=tmp_path / "diagnostics")
    actual = pl.read_csv(tmp_path / "diagnostics/Base/ifrs17.csv", infer_schema_length=None)
    rows = [
        pl.DataFrame(
            {
                "Policy_Number": [number] * MONTHS,
                "Projection_Step": list(range(MONTHS)),
                FLOWS["maintenance"]: policy.values["maintenance"],
            }
        )
        for number, policy in book.project(OPENING).items()
    ]
    agree(tmp_path, actual, pl.concat(rows), KEYS)


def renewal_table(book: Book) -> Path:
    kind = {"TERM": "term", "CREDIT_LIFE": "credit_life"}.get(book.code, "rider")
    return book.basis / f"ifrs17_renewal_expenses_{kind}.csv"


def in_its_last_years(book: Book, **values: object) -> pl.DataFrame:
    """The monthly IFRS 17 cash flows of four-year policies in month 13 or 14, over three years."""
    start = "Policy start date" if book.code == "CREDIT_LIFE" else "Policy Start Date"
    path = book.folder / "policies.csv"
    policies = pl.read_csv(path)
    given: dict[str, object] = {
        start: "2024-12-01",
        "Policy Term (Years)": 4,
        "Premium Payment Term": 4,
        **values,
    }
    columns = [pl.lit(new).alias(name) for name, new in given.items() if name in policies.columns]
    policies.with_columns(columns).write_csv(path)
    config = book.config("measurement") | {"Projection_Term": 3}
    config["IFRS17"]["Current_Curve"] = "reference_forward"
    run(book.write("measurement", config), diagnostics=book.folder / "diagnostics")
    return pl.read_csv(book.folder / "diagnostics/Base/ifrs17.csv", infer_schema_length=None)


def test_the_last_policy_year_pays_its_renewal_expense(tmp_path):
    """35 premiums of 100 are left, and each pays 1.5%: 52.50. Nobody dies or lapses."""
    book = Book(tmp_path, "TERM", 1)
    book.premium_share(lambda year: 0.015)
    for name in ("mortality", "lapse_rates_term", "commissions_term"):
        table = book.basis / f"{name}.csv"
        pl.read_csv(table).with_columns(pl.lit(0.0).alias("value")).write_csv(table)
    table = book.basis / "ifrs17_renewal_expenses_term.csv"
    fixed = pl.when(pl.col("field") == "fixed_expenses").then(0.0).otherwise(pl.col("value"))
    pl.read_csv(table).with_columns(fixed.alias("value")).write_csv(table)
    flows = in_its_last_years(book, **{"Premium Amount": 1200.0, "Premium Frequency": 12})
    assert flows["premiums"].sum() == pytest.approx(3500.0)
    assert flows["maintenance"].sum() == pytest.approx(52.5)


@pytest.mark.parametrize("code", CODES)
def test_a_policy_reads_its_own_year_beyond_the_length_of_the_projection(tmp_path, code):
    book = Book(tmp_path, code, 4)
    table = renewal_table(book)
    # A different amount in every year, and enough to see on each death.
    first = pl.col("field").replace_strict(
        {"fixed_expenses": 24.0, "claim_expenses": 900.0, "of_prem": 0.015}
    )
    pl.read_csv(table).with_columns((first * pl.col("index")).alias("value")).write_csv(table)
    start = "Policy start date" if code == "CREDIT_LIFE" else "Policy Start Date"
    actual = in_its_last_years(book, **{start: "2024-11-01"})
    names = ("maintenance", "claim_expense")
    rows = [
        pl.DataFrame(
            {
                "Policy_Number": [number] * 36,
                "Projection_Step": list(range(36)),
                **{FLOWS[name]: policy.values[name] for name in names},
            }
        )
        for number, policy in book.project(OPENING, months=36).items()
    ]
    agree(tmp_path, actual, pl.concat(rows), KEYS)


@pytest.mark.parametrize("code", ["TERM", "CREDIT_LIFE", "ACCIDENTAL_DEATH_RIDER"])
def test_a_table_that_ends_before_the_last_policy_year_is_refused(tmp_path, code):
    """Three years are enough for the projection, but the policies reach their fourth."""
    book = Book(tmp_path, code, 2)
    table = renewal_table(book)
    pl.read_csv(table).filter(pl.col("index") <= 3).write_csv(table)
    with pytest.raises(InputError, match="3 policy years, but 2 of 2 .* reach policy year 4"):
        in_its_last_years(book)


@pytest.mark.parametrize("code", ["TERM", "CREDIT_LIFE", "CRITICAL_ILLNESS_RIDER"])
def test_current_curve_discounts_from_the_first_month(tmp_path, code):
    """Month 1 already earns the first year's rate; the valuation date itself earns nothing."""
    book = Book(tmp_path, code, 2)
    engine = check(tmp_path / "measurement.json").scenarios.variables["ifrs_current"][0]
    column = "if17_current_roi"
    expected = term.curve(term.Tables(book.basis), "ifrs17_interest_rates", column, 25)
    assert engine[:25].tolist() == pytest.approx(expected, rel=1e-12)


@pytest.mark.parametrize(
    "setting",
    ["Inflation", *UNREAD],
)
def test_a_setting_moves_a_figure_or_is_reported(tmp_path, setting):
    """Move one setting away from the value that asks for nothing."""
    path = Book(tmp_path, "TERM", 6).folder / "valuation.json"
    before = [f.read_bytes() for f in run(path, output=tmp_path / "before").files]
    table = tmp_path / "basis" / "product_parameters.csv"
    chosen = (pl.col("product") == "TERM") & (pl.col("parameter") == setting)
    moved = pl.when(chosen).then(0.25).otherwise(pl.col("value"))
    pl.read_csv(table).with_columns(moved.alias("value")).write_csv(table)
    told = [item for item in check(path).findings if item.code == "basis.unread_parameter"]
    after = [f.read_bytes() for f in run(path, output=tmp_path / "after").files]
    reported = any(setting in item.message.split(": ")[-1].split(", ") for item in told)
    assert (before != after) is not reported


def test_settings_that_ask_for_nothing_are_not_reported(tmp_path):
    path = Book(tmp_path, "TERM", 2).folder / "valuation.json"
    table = tmp_path / "basis" / "product_parameters.csv"
    rows = pl.read_csv(table)
    neutral = pl.col("parameter").replace_strict(UNREAD, default=None, return_dtype=pl.Float64)
    changed = pl.when(pl.col("product") == "TERM").then(neutral).fill_null(pl.col("value"))
    rows.with_columns(changed.alias("value")).write_csv(table)
    assert not [f for f in check(path).findings if f.code == "basis.unread_parameter"]
