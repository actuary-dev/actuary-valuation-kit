"""S02 · F05: TERM policy values outside the accepted domain are rejected before any cast.

Preparation casts age, payment term, frequency and channel to integers. Before this check a
fractional entry age of 31.9 became 31, a 10-year payment term was charged on a 5-year
policy and Policy Status 999 was projected as an ordinary in-force policy. Validation now
rejects each with the rule, the column, a row count, the first data row and a remedy, and
never echoes a policy value. The documented forms keep working: a blank status, whole
numbers written with decimals, comma thousands groups and a single premium (one annual
instalment, Premium Payment Term 1).
"""

import json

import polars as pl
import pytest

from avk.api import InputError, check, preflight
from avk.demo.generate import generate

PREFIX = "[TERM] policy data: "


def _book(tmp_path, rows=4, product="TERM", **columns):
    """A seeded demo book whose third data row carries the raw `columns` values."""
    path = generate(tmp_path, product, rows, 209)
    book = tmp_path / "policies.csv"
    frame = pl.read_csv(book, infer_schema_length=0)
    frame.with_columns(
        pl.when(pl.int_range(pl.len()) == 2)
        .then(pl.lit(value, dtype=pl.String))
        .otherwise(pl.col(column))
        .alias(column)
        for column, value in columns.items()
    ).write_csv(book)
    return path


def _rejected(path) -> str:
    with pytest.raises(InputError) as caught:
        check(path)
    return str(caught.value)


@pytest.mark.parametrize(
    ("columns", "fragment"),
    [
        (
            {"Age at Policy Start": "31.9"},
            "column 'Age at Policy Start' must be a whole number of years; 1 row(s) are not, "
            "first at data row 3",
        ),
        (
            {"Policy Term (Years)": "5", "Premium Payment Term": "10"},
            "'Premium Payment Term' exceeds 'Policy Term (Years)'; 1 row(s), first at data row 3",
        ),
        ({"Policy Status": "999"}, "unrecognised Policy Status value(s); 1 row(s), first at"),
        ({"Policy Status": "0"}, "unrecognised Policy Status value(s); 1 row(s), first at"),
        ({"Policy Status": "Active"}, "unrecognised Policy Status value(s); 1 row(s), first at"),
        ({"Premium Frequency": "12.5"}, "column 'Premium Frequency' must be one of [1, 2, 3, 4"),
        ({"Premium Frequency": "0"}, "column 'Premium Frequency' must be one of [1, 2, 3, 4"),
        ({"Distribution Channel": "0.5"}, "column 'Distribution Channel' must be a whole number"),
        ({"Sum Assured": "1,5"}, "column 'Sum Assured' has ambiguous digit grouping"),
        ({"Premium Amount": "12,00"}, "column 'Premium Amount' has ambiguous digit grouping"),
        ({"Age at Policy Start": "nan"}, "column 'Age at Policy Start' has non-numeric value(s)"),
        ({"Sum Assured": "inf"}, "column 'Sum Assured' has non-numeric value(s)"),
    ],
    ids=[
        "fractional-age",
        "payment-after-cover",
        "status-999",
        "status-0",
        "status-text",
        "fractional-frequency",
        "zero-frequency",
        "fractional-channel",
        "comma-decimal",
        "comma-cents",
        "nan-age",
        "infinite-sum-assured",
    ],
)
def test_out_of_domain_value_is_rejected(tmp_path, columns, fragment):
    message = _rejected(_book(tmp_path, **columns))
    assert PREFIX + fragment in message, message
    # Masked context: no policy number or raw value is echoed.
    assert "DEMO" not in message
    for value in columns.values():
        if value not in ("0", "5", "10"):
            assert repr(value) not in message and f" {value} " not in message


def test_status_message_names_the_remedy(tmp_path):
    message = _rejected(_book(tmp_path, **{"Policy Status": "999"}))
    assert "Policy Status must be 1 or blank" in message
    assert "model owner" in message


def test_frequency_must_divide_the_year(tmp_path):
    """A basis may list a modal factor for 5 instalments, but the premium and lapse timing
    count 12 / frequency whole months between instalments."""
    path = _book(tmp_path, **{"Premium Frequency": "5"})
    cfg = json.loads(path.read_text())
    table = cfg["Inputs"]["Replace"]["premium_frequency_factors"]["Path"]
    factors = pl.read_csv(table)
    extra = factors.filter(pl.col("frequency") == 4).with_columns(
        pl.lit(5, dtype=factors["frequency"].dtype).alias("frequency")
    )
    pl.concat([factors, extra]).write_csv(table)
    message = _rejected(path)
    assert PREFIX + "column 'Premium Frequency' must be one of [1, 2, 3, 4, 6, 12]" in message


@pytest.mark.parametrize(
    "columns",
    [
        {"Age at Policy Start": "31.0", "Policy Term (Years)": "20.0"},
        {"Policy Term (Years)": "10", "Premium Payment Term": "10"},
        {"Policy Term (Years)": "10", "Premium Payment Term": "1", "Premium Frequency": "1"},
        {"Policy Status": ""},
        {"Policy Status": "1.0"},
        {"Sum Assured": "140,000", "Premium Amount": "1,234.50"},
    ],
    ids=[
        "whole-written-with-decimals",
        "payment-equals-term",
        "single-premium",
        "blank-status",
        "status-one-with-decimal",
        "thousands-groups",
    ],
)
def test_documented_forms_are_accepted(tmp_path, columns):
    assert check(_book(tmp_path, **columns)).points.frame.height == 4


def test_every_status_blank_is_accepted(tmp_path):
    path = generate(tmp_path, "TERM", 4, 209)
    book = tmp_path / "policies.csv"
    pl.read_csv(book).with_columns(pl.lit(None).alias("Policy Status")).write_csv(book)
    assert check(path).points.frame.height == 4


def test_preflight_and_run_agree(tmp_path):
    from avk.api import run

    path = _book(tmp_path, **{"Age at Policy Start": "31.9"})
    [failed] = preflight(path)
    assert not failed.ok and "'Age at Policy Start' must be a whole number" in failed.message
    with pytest.raises(InputError, match="'Age at Policy Start' must be a whole number"):
        run(path)


def test_rows_are_counted_across_the_book(tmp_path):
    path = generate(tmp_path, "TERM", 6, 209)
    book = tmp_path / "policies.csv"
    pl.read_csv(book, infer_schema_length=0).with_columns(
        pl.when(pl.int_range(pl.len()) >= 3)
        .then(pl.lit("40.5"))
        .otherwise(pl.col("Age at Policy Start"))
        .alias("Age at Policy Start")
    ).write_csv(book)
    message = _rejected(path)
    assert "3 row(s) are not, first at data row 4" in message


@pytest.mark.parametrize("product", ["ACCIDENTAL_DEATH_RIDER", "DISABILITY_RIDER"])
def test_riders_share_the_rules(tmp_path, product):
    message = _rejected(_book(tmp_path, product=product, **{"Age at Policy Start": "31.9"}))
    assert "'Age at Policy Start' must be a whole number of years" in message
