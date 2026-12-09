"""Protection products annualise a due instalment using the modal factor."""

import json

import polars as pl
import pytest

from avk.api import run
from avk.demo.generate import generate
from avk.testing.parity import compare


@pytest.mark.parametrize(
    "product", ["TERM", "ACCIDENTAL_DEATH_RIDER", "CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER"]
)
def test_annualised_premium_for_opening_lives(tmp_path, product):
    path = generate(tmp_path, product, 5, 209)
    cfg = json.loads(path.read_text())
    cfg.update(Projection_Term=1, Output_seriatim_cf_flag=1)
    path.write_text(json.dumps(cfg))

    annual_premium = 1200.0
    book = tmp_path / "policies.csv"
    # The first four policies are at month 13 at step 1, when every mode is due.
    # The last policy is at month 14, when its annual instalment is not due.
    pl.read_csv(book).with_columns(
        pl.Series("Policy Start Date", ["2025-01-01"] * 4 + ["2024-12-01"]),
        pl.Series("Premium Frequency", [1, 2, 4, 12, 1]),
        pl.lit(annual_premium).alias("Premium Amount" if product == "TERM" else "Rider Premium"),
    ).write_csv(book)
    factors = tmp_path / "basis" / "premium_frequency_factors.csv"
    pl.read_csv(factors).with_columns(
        pl.col("frequency").replace_strict({1: 1.0, 2: 0.51, 4: 0.2575, 12: 0.0875}).alias("value")
    ).write_csv(factors)

    run(path)
    output = tmp_path / "output" / "valuation"
    step_one = pl.read_csv(output / f"{product}_Base_output.csv").filter(
        pl.col("Projection_Step") == 1
    )
    expected = step_one.select(
        "Policy_Number",
        (
            pl.when(pl.col("Policy_Month") == 13).then(annual_premium).otherwise(0.0)
            * pl.col("decrements_lives_so_begin_BE")
        ).alias("Annualised_premium"),
    ).sort("Policy_Number")
    candidate = pl.read_csv(output / f"{product}_Base_seriatim_output.csv").select(expected.columns)
    candidate.sort("Policy_Number").write_csv(tmp_path / "candidate.csv")
    expected.write_csv(tmp_path / "expected.csv")
    compare(
        tmp_path / "candidate.csv",
        tmp_path / "expected.csv",
        classes={"Policy_Number": "identifier", "Annualised_premium": "value"},
    ).assert_ok()
