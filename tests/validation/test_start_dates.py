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
