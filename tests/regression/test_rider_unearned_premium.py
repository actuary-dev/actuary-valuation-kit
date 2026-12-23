"""The unearned premium of a rider follows its own instalments and ends with the last one.

Hand calculation: annual premium 24,000, two years of cover, one year of payments, start
1 October 2025, valuation 31 December 2025. Step 1 is policy month 4 and step 9 is month 12.
Half of the current month is still to come, so a yearly premium leaves 24,000 x 8.5 / 12 = 17,000
at step 1 and 1,000 at step 9. A quarterly instalment of 6,000 leaves 5,000, 3,000 and 1,000 in
turn, and a monthly instalment of 2,000 leaves 1,000 every month. Nothing is left after month 12.

Someone who has claimed for critical illness or disability pays no more rider premium. With half
of the active lives claiming every month and nobody dying or lapsing, the reserve per life is
17,000 / 2 = 8,500 at step 1, 15,000 / 4 = 3,750 at step 2 and 13,000 / 8 = 1,625 at step 3.
"""

import json

import polars as pl
import pytest

from avk.api import run
from avk.demo.generate import generate

LEFT = {
    1: [24_000 * (12 - month + 0.5) / 12 for month in range(4, 13)],
    4: [5_000.0, 3_000.0, 1_000.0] * 3,
    12: [1_000.0] * 9,
}


@pytest.mark.parametrize(
    "product", ["ACCIDENTAL_DEATH_RIDER", "CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER"]
)
def test_unearned_premium_follows_the_instalments(tmp_path, product):
    path = generate(tmp_path, product, len(LEFT), 209)
    settings = json.loads(path.read_text())
    settings |= {"Projection_Term": 2, "Output_seriatim_cf_flag": 1}
    path.write_text(json.dumps(settings))
    fields = {
        "Policy Start Date": "2025-10-01",
        "Policy Term (Years)": 2,
        "Premium Payment Term": 1,
        "Rider Premium": 24_000.0,
    }
    book = tmp_path / "policies.csv"
    pl.read_csv(book).with_columns(
        *(pl.lit(value).alias(name) for name, value in fields.items()),
        pl.Series("Policy Number", [f"P{f}" for f in LEFT]),
        pl.Series("Premium Frequency", list(LEFT)),
    ).write_csv(book)
    run(path)
    output = pl.read_csv(tmp_path / f"output/valuation/{product}_Base_output.csv")
    for frequency, left in LEFT.items():
        upr = output.filter(Policy_Number=f"P{frequency}")["cashflows_upr_reserving"]
        assert upr[0] == 0.0
        assert upr[1:10].to_list() == pytest.approx(left)
        assert upr[10:].to_list() == [0.0] * (len(upr) - 10)


@pytest.mark.parametrize("product", ["CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER"])
def test_a_claimant_brings_no_unearned_premium(tmp_path, product):
    path = generate(tmp_path, product, 1, 209)
    settings = json.loads(path.read_text())
    settings |= {"Projection_Term": 2, "Output_seriatim_cf_flag": 1}
    path.write_text(json.dumps(settings))
    book = tmp_path / "policies.csv"
    fields = {
        "Policy Start Date": "2025-10-01",
        "Policy Term (Years)": 2,
        "Premium Payment Term": 1,
        "Premium Frequency": 1,
        "Sum Assured": 1.0,
        "Rider Premium": 24_000.0,
        "Base Premium": 0.0,
    }
    pl.read_csv(book).with_columns(
        *(pl.lit(v).alias(name) for name, v in fields.items())
    ).write_csv(book)
    rates = {"morbidity": 1 - 0.5**12, "mortality": 0.0, "lapse_rates_term": 0.0}
    for table, rate in rates.items():
        file = tmp_path / f"basis/{table}.csv"
        pl.read_csv(file).with_columns(value=pl.lit(rate)).write_csv(file)
    file = tmp_path / "basis/product_parameters.csv"
    margin = pl.col("parameter").str.starts_with("prudent_margin_mor")
    pl.read_csv(file, infer_schema_length=None).with_columns(
        value=pl.when(margin).then(0.0).otherwise(pl.col("value"))
    ).write_csv(file)
    run(path)
    output = pl.read_csv(tmp_path / f"output/valuation/{product}_Base_output.csv")
    for column in ("cashflows_gross_reserve_pp_reserving", "cashflows_net_reserve_pp_reserving"):
        assert output[column][1:4].to_list() == pytest.approx([8_500.0, 3_750.0, 1_625.0])
