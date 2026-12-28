"""Published examples worked again by AVK. Only the numbers needed for the comparison are here.

- IFRS 17 Illustrative Examples, Example 1 (International Accounting Standards Board):
  https://www.ifrs.org/content/dam/ifrs/publications/html-standards/english/2025/issued/ifrs17-ie.html
- Standard Ultimate Life Table at 5% (Society of Actuaries, tables for Exam FAM, October 2024):
  https://www.soa.org/globalassets/assets/files/edu/2024/fall/2024-10-exam-fam-tables.pdf
  Its death rates follow Makeham's law with A = 0.00022, B = 0.0000027 and c = 1.124.
"""

import math

import numpy as np
import polars as pl
import pytest

from avk.api import run
from avk.demo.generate import generate
from avk.model.measures.ifrs17 import measurement, recognition


@pytest.mark.parametrize(
    "yearly_outflow, value, margin, loss",
    [(200.0, 545, 235, 0), (400.0, 1089, 0, 309)],
    ids=["profitable", "onerous"],
)
def test_ifrs17_example_1_first_recognition(yearly_outflow, value, margin, loss):
    """Premiums of 900 at once, three years of outflows at 5%, a risk adjustment of 120."""
    nothing = np.zeros((1, 4))
    premiums, claims = nothing.copy(), nothing.copy()
    premiums[0, 1], claims[0, 1:] = 900.0, yearly_outflow
    grid = dict.fromkeys(
        ("acquisition", "maintenance", "claim_expense", "coverage", "ri_premiums", "ri_recoveries"),
        nothing,
    )
    rates = np.full(4, 0.05)
    outflows = sum(yearly_outflow / 1.05**year for year in (1, 2, 3))
    grid |= {"premiums": premiums, "claims": claims}
    m = {k: v[:, 0] for k, v in measurement(grid, rates, rates, 120 / outflows, 0.0).items()}
    zero, one = np.zeros(1), np.ones(1)
    r = recognition(m["bel_locked"], m["ra_locked"], zero, zero, m["pv_claims"], zero, one)
    # The standard prints whole currency units.
    assert round(m["pv_claims"][0]) == value
    assert round(m["bel_locked"][0]) == value - 900
    assert round(r["csm_at_recognition"][0]) == margin
    assert round(r["loss_component"][0]) == loss


# Age: annuity-due for 10 and 20 years, pure endowment for 10 and 20 years.
STANDARD_TABLE = {
    30: (8.0961, 13.0410, 0.61152, 0.37254),
    45: (8.0751, 12.9391, 0.60655, 0.35994),
    60: (7.9555, 12.3816, 0.57864, 0.29508),
}


def makeham(age: int) -> float:
    a, b, c = 0.00022, 0.0000027, 1.124
    return 1 - math.exp(-a - b / math.log(c) * c**age * (c - 1))


def test_standard_ultimate_life_table_annuities_and_endowments(tmp_path):
    """Yearly premiums are a life annuity-due; the survivors at maturity a pure endowment."""
    path = generate(tmp_path, "TERM", 6, 1)
    basis = tmp_path / "basis"

    def rewrite(name: str, value: pl.Expr) -> None:
        file = basis / f"{name}.csv"
        pl.read_csv(file).with_columns(value.alias("value")).write_csv(file)

    rewrite("mortality", pl.col("age").map_elements(makeham, return_dtype=pl.Float64))
    rewrite("mortality_loadings_term", pl.lit(1.0))
    rewrite("lapse_rates_term", pl.lit(0.0))
    rewrite("interest_rates", pl.lit(0.05))
    cells = [(age, years) for age in STANDARD_TABLE for years in (10, 20)]
    policies = pl.read_csv(tmp_path / "policies.csv").with_columns(
        pl.lit("2026-01-01").alias("Policy Start Date"),
        pl.Series("Age at Policy Start", [age for age, _ in cells]),
        pl.Series("Policy Term (Years)", [years for _, years in cells]),
        pl.Series("Premium Payment Term", [years for _, years in cells]),
        pl.lit(1).alias("Premium Frequency"),
        pl.lit(1000.0).alias("Premium Amount"),
    )
    policies.write_csv(tmp_path / "policies.csv")
    path.write_text(
        path.read_text().replace('"Output_seriatim_cf_flag": 0', '"Output_seriatim_cf_flag": 1')
    )
    files = {f.name: f for f in run(path).files}
    values = pl.read_csv(files["TERM_Base_seriatim_output.csv"])
    monthly = pl.read_csv(files["TERM_Base_output.csv"], infer_schema_length=None)
    for number, (age, years) in zip(policies["Policy Number"], cells, strict=True):
        published = STANDARD_TABLE[age]
        premiums = values.filter(pl.col("Policy_Number") == number)["MCEV_PV_PREMIUM_BE"].item()
        assert round(premiums / 1000, 4) == published[years // 10 - 1]
        matured = monthly.filter(pl.col("Policy_Number") == number)["DECREMENTS_MATURITIES_BE"]
        assert round(matured.sum() / 1.05**years, 5) == published[years // 10 + 1]
