"""The unearned premium of a rider follows its own instalments and ends with the last one.

Hand calculation: annual premium 24,000, two years of cover, one year of payments, start
1 October 2025, valuation 31 December 2025. Step 1 is policy month 4 and step 9 is month 12.
Half of the current month is still to come, so a yearly premium leaves 24,000 x 8.5 / 12 = 17,000
at step 1 and 1,000 at step 9. A quarterly instalment of 6,000 leaves 5,000, 3,000 and 1,000 in
turn, and a monthly instalment of 2,000 leaves 1,000 every month. Nothing is left after month 12.

Someone who has claimed for critical illness or disability pays no more rider premium. With half
of the active lives claiming every month and nobody dying or lapsing, the reserve per life is
17,000 / 2 = 8,500 at step 1, 15,000 / 4 = 3,750 at step 2 and 13,000 / 8 = 1,625 at step 3.
When nobody has claimed, a life holds its whole unearned premium, however few are left.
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
        upr = output.filter(Policy_Number=f"P{frequency}")["CASHFLOWS_UPR_RESERVING"]
        assert upr[0] == 0.0
        assert upr[1:10].to_list() == pytest.approx(left)
        assert upr[10:].to_list() == [0.0] * (len(upr) - 10)


CLAIMS = {"morbidity": 1 - 0.5**12, "mortality": 0.0, "lapse_rates_term": 0.0}
LAPSES = {"morbidity": 0.0, "mortality": 0.0, "lapse_rates_term": 1 - 1e-10}


@pytest.mark.parametrize("product", ["CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER"])
@pytest.mark.parametrize(
    ("rates", "frequency", "held"),
    [
        (CLAIMS, 1, {1: 8_500.0, 2: 3_750.0, 3: 1_625.0}),
        (LAPSES, 12, {1: 1_000.0, 8: 1_000.0, 9: 1_000.0}),
    ],
    ids=["half claim every month", "almost everybody lapses"],
)
def test_only_active_lives_bring_an_unearned_premium(tmp_path, product, rates, frequency, held):
    path = generate(tmp_path, product, 1, 209)
    settings = json.loads(path.read_text())
    settings |= {"Projection_Term": 2, "Output_seriatim_cf_flag": 1}
    path.write_text(json.dumps(settings))
    book = tmp_path / "policies.csv"
    fields = {
        "Policy Start Date": "2025-10-01",
        "Policy Term (Years)": 2,
        "Premium Payment Term": 1,
        "Premium Frequency": frequency,
        "Sum Assured": 1.0,
        "Rider Premium": 24_000.0,
        "Base Premium": 0.0,
    }
    pl.read_csv(book).with_columns(
        *(pl.lit(v).alias(name) for name, v in fields.items())
    ).write_csv(book)
    for table, rate in rates.items():
        file = tmp_path / f"basis/{table}.csv"
        pl.read_csv(file).with_columns(value=pl.lit(rate)).write_csv(file)
    file = tmp_path / "basis/product_parameters.csv"
    margin = pl.col("parameter").str.contains("^prudent_margin_(mor|lapse)")
    pl.read_csv(file, infer_schema_length=None).with_columns(
        value=pl.when(margin).then(0.0).otherwise(pl.col("value"))
    ).write_csv(file)
    run(path)
    output = pl.read_csv(tmp_path / f"output/valuation/{product}_Base_output.csv")
    for column in ("CASHFLOWS_GROSS_RESERVE_PP_RESERVING", "CASHFLOWS_NET_RESERVE_PP_RESERVING"):
        assert {step: output[column][step] for step in held} == pytest.approx(held)
