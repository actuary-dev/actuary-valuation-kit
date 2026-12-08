"""TERM and rider terms are whole numbers of years; a fractional term is rejected, not altered.

Preparation counted whole years: a 2.75-year premium payment term was charged as 2 years,
and a 2.7-year policy term never matured, so the policy stayed in force to the horizon.
"""

import json

import polars as pl
import pytest

from avk.api import InputError, check
from avk.demo.generate import generate

COLUMNS = ("Premium Payment Term", "Policy Term (Years)")


def _book(tmp_path, product, policy_term, payment_term):
    path = generate(tmp_path, product, 8, 209)
    cfg = json.loads(path.read_text())
    book = tmp_path / "policies.csv"
    frame = pl.read_csv(book, infer_schema_length=0)
    frame.with_columns(
        pl.when(pl.int_range(pl.len()) == 2)
        .then(pl.lit(policy_term))
        .otherwise(pl.col("Policy Term (Years)"))
        .alias("Policy Term (Years)"),
        pl.when(pl.int_range(pl.len()) == 2)
        .then(pl.lit(payment_term))
        .otherwise(pl.col("Premium Payment Term"))
        .alias("Premium Payment Term"),
    ).write_csv(book)
    cfg["Projection_Term"] = 5
    path.write_text(json.dumps(cfg))
    return path


@pytest.mark.parametrize("product", ["TERM", "ACCIDENTAL_DEATH_RIDER", "DISABILITY_RIDER"])
@pytest.mark.parametrize(
    ("policy_term", "payment_term", "column"),
    [("30", "2.75", COLUMNS[0]), ("2.7", "2", COLUMNS[1]), ("30.5", "20.25", COLUMNS[0])],
    ids=["payment-term", "policy-term", "both"],
)
def test_fractional_term_is_rejected(tmp_path, product, policy_term, payment_term, column):
    path = _book(tmp_path, product, policy_term, payment_term)
    with pytest.raises(InputError) as caught:
        check(path)
    message = str(caught.value)
    assert f"'{column}' must be a whole number of years" in message
    assert "data row 3" in message


@pytest.mark.parametrize("product", ["TERM", "ACCIDENTAL_DEATH_RIDER"])
def test_whole_year_terms_written_with_decimals_are_accepted(tmp_path, product):
    check(_book(tmp_path, product, "30.0", "3.0"))
