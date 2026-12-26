"""Faults the independent calculator found, each in its smallest case.

Every test states the right behaviour. A test of an open fault is expected to fail until the
fault is mended. Those marks are strict, so a repair turns them into failures that ask for the
mark to be removed.
"""

import polars as pl
import pytest

from avk.api import check, run
from avk.products.term.validation import UNREAD

from . import term
from .book import MONTHS, OPENING, Book, agree
from .test_general_measurement import FLOWS, KEYS


@pytest.mark.parametrize(
    "frequency",
    [
        1,
        pytest.param(
            12,
            marks=pytest.mark.xfail(
                strict=True,
                raises=AssertionError,
                reason="The premium share of the renewal expense is left out of the first month "
                "and then follows years counted from the valuation date, not policy years.",
            ),
        ),
    ],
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


@pytest.mark.parametrize("code", ["TERM", "CREDIT_LIFE", "CRITICAL_ILLNESS_RIDER"])
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="The current curve is moved by the months left in the financial year plus one, and "
    "the months before it carry no interest.",
)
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
