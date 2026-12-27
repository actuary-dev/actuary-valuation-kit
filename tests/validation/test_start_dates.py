"""Policies that start after the valuation date, and starts late in a month, worked by hand."""

from datetime import date
from pathlib import Path

import polars as pl
import pytest

from avk.api import run

from .book import Book

RIDERS = ("ACCIDENTAL_DEATH_RIDER", "CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER")


def rewrite(path: Path, *columns: pl.Expr) -> None:
    pl.read_csv(path).with_columns(columns).write_csv(path)


def test_nobody_dies_of_a_catastrophe_before_the_cover_starts(tmp_path):
    """Cover of 100,000 from 1 April 2026, three quarters of it ceded, valued at 31 December 2025.

    No one dies or lapses and there are no expenses, so 1% of the lives costs 1% of 25,000 less
    the liability per policy. The best estimate counts the policy from the end of March, the
    month before its cover starts.
    """
    book = Book(tmp_path, "TERM", 1)
    given = {
        "Policy Start Date": "2026-04-01",
        "Policy Term (Years)": 5,
        "Premium Payment Term": 5,
        "Sum Assured": 100_000.0,
    }
    rewrite(tmp_path / "policies.csv", *(pl.lit(v).alias(k) for k, v in given.items()))
    for name in ("mortality", "lapse_rates_term", "commissions_term"):
        rewrite(book.basis / f"{name}.csv", pl.lit(0.0).alias("value"))
    limits = {
        "Reinsurance Retention Limit abs": 0.0,
        "Reinsurance Retention Limit proportion": 0.75,
    }
    limit = pl.col("parameter").replace_strict(limits, default=None, return_dtype=pl.Float64)
    rewrite(book.basis / "product_parameters.csv", limit.fill_null(pl.col("value")).alias("value"))
    # The catastrophe is taken at once, as a share of the lives.
    at_once = pl.col("risk") == "life catastrophe"
    columns = {
        "target": "none", "method": "catastrophe", "additive": 0.0, "start_month": 0,
        "end_month": 0, "factor": 0.01,
    }  # fmt: skip
    rewrite(
        tmp_path / "stresses.csv",
        *(pl.when(at_once).then(pl.lit(v)).otherwise(k).alias(k) for k, v in columns.items()),
    )
    run(book.write("capital", book.config("capital")))
    found = pl.read_csv(tmp_path / "output/capital/TERM_StressCapital_aggregate_output.csv")
    run(book.write("valuation", book.config("valuation")))
    valued = pl.read_csv(tmp_path / "output/valuation/TERM_Base_aggregate_output.csv")
    valued.columns = [name.upper() for name in valued.columns]
    capital = found["CAPITAL_LIFE CATASTROPHE"].to_list()
    income = valued["MCEV_BEL_BE"].to_list()  # what the policy is still worth to the insurer
    assert capital[:3] == [0.0, 0.0, 0.0] and income[:3] == [0.0, 0.0, 0.0]
    for step in (3, 4, 20):
        assert income[step] > 0
        assert capital[step] == pytest.approx(0.01 * (25_000 + income[step]), rel=1e-9)


def test_a_rider_that_starts_on_the_31st_pays_in_its_first_month(tmp_path):
    """Valued at 28 February 2026. A yearly premium of 1,200 falls due on 31 March."""
    book = Book(tmp_path, "ACCIDENTAL_DEATH_RIDER", 1)
    given = {"Policy Start Date": "2026-03-31", "Rider Premium": 1_200.0, "Premium Frequency": 1}
    rewrite(tmp_path / "policies.csv", *(pl.lit(v).alias(k) for k, v in given.items()))
    config = book.config("valuation") | {"Valuation_Date": "2026-02-28"}
    run(book.write("valuation", config))
    found = pl.read_csv(
        tmp_path / "output/valuation/ACCIDENTAL_DEATH_RIDER_Base_aggregate_output.csv"
    )
    found.columns = [name.upper() for name in found.columns]
    assert found["CASHFLOWS_BE_PREMIUMS_BE"].to_list()[:3] == [0.0, 1_200.0, 0.0]


@pytest.mark.parametrize("code", RIDERS)
@pytest.mark.parametrize("valued", [date(2026, 2, 28), date(2026, 6, 30)])
def test_at_a_month_end_the_day_of_the_start_does_not_count(tmp_path, code, valued):
    """A start on the 1st and one on the 31st of the same month give the same figures, also at
    the month end before the start, where IFRS 17 measures new business."""
    tables = []
    for day in (1, 31):
        book = Book(tmp_path / str(day), code, 3)
        starts = pl.Series("Policy Start Date", [f"2026-03-{day:02}", f"2026-01-{day:02}"] * 2)
        rewrite(book.folder / "policies.csv", starts.head(3))
        for name in ("valuation", "measurement"):
            run(book.write(name, book.config(name) | {"Valuation_Date": valued.isoformat()}))
        output = book.folder / "output"
        tables.append(
            {
                str(f.relative_to(output)): pl.read_csv(f, infer_schema_length=None)
                .drop("START", strict=False)  # the start date itself
                .write_csv()
                for f in output.rglob("*_output.csv")
            }
        )
    assert tables[0] and tables[0] == tables[1]
