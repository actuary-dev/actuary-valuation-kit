"""Section 7702 on invented accounts, both reserve calculations and the public files."""

import json
import math
from pathlib import Path

import numba
import numpy as np
import polars as pl
import pytest

from avk.api import InputError, check, run
from avk.demo.generate import generate
from avk.products.us_universal_life import bindings as b
from avk.products.us_universal_life.reserve import (
    Terms,
    benefits,
    close,
    level_premium,
    need,
    reserve,
)
from avk.runtime.errors import ConfigError
from tests.us.test_us_universal_life import update

CORRIDOR = {"Method": "corridor"}
CASH = {"Method": "cash_value_test", "Interest_Rate": 0.05}
FLAG = "TAX_BENEFIT_RAISED"


@pytest.fixture
def book(tmp_path):
    generate(tmp_path, b.CODE, 4, 209)
    policies = tmp_path / "policies.csv"
    pl.read_csv(policies).with_columns(
        pl.lit("2025-01-01").alias("Policy Start Date"),
        pl.lit(40).alias("Age at Policy Start"),
        pl.lit(8).alias("Policy Term (Years)"),
        pl.lit(6).alias("Guarantee Term (Years)"),
        pl.lit(8).alias("Premium Payment Term"),
        pl.lit(0).alias("Planned Premium"),
        pl.lit(1000).alias("Face Amount"),
        pl.Series("Death Benefit Option", ["Level", "Increasing"] * 2),
        pl.Series("Account Value", [2000, 2000, 100, 100]),
        pl.lit(1500).alias("Guarantee Account"),
        pl.lit(10).alias("Guarantee Monthly Charge"),
    ).write_csv(policies)
    for name in (b.COI, b.GUARANTEE, b.MAXIMUM):
        path = tmp_path / f"basis/{name}.csv"
        pl.read_csv(path).with_columns(pl.lit(0.12).alias("value")).write_csv(path)
    return tmp_path


@pytest.mark.parametrize("method", [CORRIDOR, CASH])
def test_gaap_refuses_a_raised_benefit(book, method):
    path = book / "us_gaap.json"
    update(path, US_7702=method)
    with pytest.raises(ConfigError, match="USGAAP.*higher death benefit.*US_7702"):
        check(path)


def test_corridor(book):
    path = book / "valuation.json"
    update(path, US_7702=CORRIDOR)
    values = check(path).tables[b.FACTORS].values
    ages = [0, 40, 42, 45, 49, 50, 55, 60, 65, 70, 75, 87, 90, 93, 95]
    assert values[ages, 0].tolist() == [
        2.5,
        2.5,
        2.36,
        2.15,
        1.91,
        1.85,
        1.5,
        1.3,
        1.2,
        1.15,
        1.05,
        1.05,
        1.05,
        1.02,
        1,
    ]


def test_named_table_and_endowment(book):
    path = book / "valuation.json"
    inputs = json.loads(path.read_text())["Inputs"]
    table = book / "mortality.csv"
    flat = pl.read_csv(book / f"basis/{b.COI}.csv").with_columns(pl.lit(0.2).alias("value"))
    inputs["Replace"]["short"] = {"Path": str(table), "Format": "avk_mortality_v1"}
    update(path, Inputs=inputs, US_7702={**CASH, "Mortality_Table": "short"})
    flat.filter(pl.col("age") <= 93).write_csv(table)
    with pytest.raises(ConfigError, match="ends at age 93"):
        check(path)
    flat.filter(pl.col("age") <= 94).write_csv(table)
    report = check(path)
    values = report.tables[b.FACTORS].values[:, 0]
    assert "meet the law" in " ".join(report.notes)
    # At age 93 pay at year one on death and year two on every other path.
    assert values[93:] == pytest.approx([1 / (0.2 / 1.05 + 0.8 / 1.05**2), 1.05, 1])
    update(path, US_7702=CASH)
    report = check(path)
    assert report.tables[b.FACTORS].values[99:, 0] == pytest.approx([1.05, 1])


@pytest.mark.parametrize(
    "setting",
    [
        {"Method": "cash_value_test"},
        {**CASH, "Interest_Rate": -1},
        {**CORRIDOR, "Interest_Rate": 0.04},
        {"Method": "unknown"},
    ],
)
def test_invalid_choice(book, setting):
    path = book / "valuation.json"
    update(path, US_7702=setting)
    with pytest.raises(ConfigError, match="US_7702"):
        check(path)


@pytest.mark.parametrize("method", [CORRIDOR, CASH])
def test_claim_risk_and_guarantee(book, method):
    path = book / "valuation.json"
    update(path, US_7702=method, Output_seriatim_cf_flag=1)
    result = run(path)
    notes = " ".join(result.notes)
    for words in ("guideline premium limits", "seven-pay test", "changes after issue"):
        assert words in notes
    out = book / "output/valuation"
    detail = pl.read_csv(out / f"{b.CODE}_Base_output.csv")
    flags = pl.read_csv(out / f"{b.CODE}_Base_seriatim_output.csv")[FLAG]
    # At valuation the third policy's class has a cash value factor above 10.
    assert flags.to_list() == [1, 1, int(method == CASH), 0]
    for index, rows in enumerate(detail.partition_by("Policy_Number")):
        first = rows.row(1, named=True)
        f = first["TAX_FACTOR"]
        if method == CORRIDOR:
            assert f == 2.36
        y = (2000 if index < 2 else 100) - 6
        risk = max(1000 if index % 2 else 1000 - y, (f - 1) * y)
        assert first["CONTRACT_NET_AMOUNT_AT_RISK"] == pytest.approx(risk)
        assert first["CONTRACT_COI_CHARGE"] == pytest.approx(risk * 0.01)
        assert first["CONTRACT_GUARANTEE_ACCOUNT"] == pytest.approx(1490 * (1 - 0.01 * (f - 1)))
        a = rows["LEDGER_ACCOUNT_END_PP"].to_numpy()
        own = 1000 + a if index % 2 else np.maximum(1000, a)
        death = rows["CONTRACT_DEATH_BENEFIT_PP"].to_numpy()
        assert (death >= own).all()
        np.testing.assert_allclose(
            death, np.maximum(own, rows["TAX_FACTOR"].to_numpy() * a), rtol=1e-12
        )
        assert rows[FLAG].max() == flags[index]


def test_lapse_is_not_tax_mortality(book):
    path = book / "valuation.json"
    inputs = json.loads(path.read_text())["Inputs"]
    table = book / "lapse.csv"
    pl.DataFrame({"year": range(1, 44)}).join(
        pl.DataFrame({"channel": range(4)}), how="cross"
    ).with_columns(pl.lit(0.3).alias("value")).write_csv(table)
    inputs["Replace"]["wrong"] = {"Path": str(table), "Format": "avk_lapse_v1"}
    update(path, Inputs=inputs, US_7702={**CASH, "Mortality_Table": "wrong"})
    with pytest.raises(ConfigError, match="Mortality_Table"):
        check(path)


def test_opening_anniversary(book):
    policies = book / "policies.csv"
    pl.read_csv(policies).head(1).with_columns(
        pl.lit("2026-01-01").alias("Policy Start Date"),
        pl.lit(44).alias("Age at Policy Start"),
        pl.lit(1000).alias("Account Value"),
        pl.lit(2180).alias("Face Amount"),
    ).write_csv(policies)
    path = book / "valuation.json"
    update(path, US_7702=CORRIDOR, Output_seriatim_cf_flag=1)
    run(path)
    rows = pl.read_csv(book / f"output/valuation/{b.CODE}_Base_output.csv")
    assert rows["TAX_FACTOR"][:2].to_list() == [2.15, 2.15]
    assert rows["CONTRACT_DEATH_BENEFIT_PP"][0] == 2180
    assert rows[FLAG][0] == 0
    flags = pl.read_csv(book / f"output/valuation/{b.CODE}_Base_seriatim_output.csv")
    assert flags[FLAG].to_list() == [0]


def test_nonbinding_minimum_keeps_guarantee_at_face():
    a = Terms(100.0, True, 6, 1, 0.0, 0.0, 1.0, np.zeros(6))
    args = (np.full(6, 0.12), 0.04, 0.01, 71, 50.0, 0.0, True)
    ordinary = benefits(a, *args)
    assert benefits(a._replace(factors=np.ones(6)), *args) == ordinary
    # A minimum of 200 adds 50 above the option benefit of 150.
    assert benefits(a._replace(factors=np.full(6, 4.0)), *args) == pytest.approx(
        1.5 * ordinary, rel=1e-12
    )


def test_denominator_reports_source_row(book):
    path = book / "valuation.json"
    inputs = json.loads(path.read_text())["Inputs"]
    table = book / "zero.csv"
    pl.read_csv(book / f"basis/{b.COI}.csv").with_columns(pl.lit(0).alias("value")).write_csv(table)
    inputs["Replace"]["zero"] = {"Path": str(table), "Format": "avk_mortality_v1"}
    policies = book / "policies.parquet"
    rows = pl.read_csv(book / "policies.csv")
    pl.concat([rows, rows.head(1)]).with_columns(
        pl.Series("Age at Policy Start", [60] * 4 + [40]),
        pl.int_range(pl.len()).cast(pl.String).alias("Policy Number"),
    ).write_parquet(policies)
    inputs["Replace"][b.POLICY_TABLE].update(Path=str(policies), Source="parquet")
    update(
        path,
        Inputs=inputs,
        Batch_Size=2,
        US_7702={**CASH, "Interest_Rate": 0.10, "Mortality_Table": "zero"},
    )
    with pytest.raises(InputError, match="US_7702.*data row 5"):
        check(path)


def test_tax_column_reference():
    page = (Path(__file__).parents[2] / "docs/reference/output-columns.md").read_text(
        encoding="utf8"
    )
    assert "`TAX_FACTOR`" in page
    assert page.count("`TAX_BENEFIT_RAISED`") == 2


def test_reverse_charges_and_both_reserve_values():
    a = Terms(100.0, False, 6, 1, 100.0, 0.0, 1.0, np.full(6, 0.12), np.full(6, 2.5))
    # The last fee and insurance need 100 + 1 / 1.01. One month earlier the floor binds.
    assert need(a, 70, 0.0) == pytest.approx(100 + (100 + 1 / 1.01) / 0.985)
    balance = 0.0
    premium = level_premium(a)
    for m in range(72):
        balance = close(a, m, balance, premium)
    assert balance == pytest.approx(0, abs=1e-8)
    result = reserve(a, a, np.full(6, 0.12), 0.04, 0.04, 71, 500.0, 500.0, 0.8)
    discount = 1.04 ** (-1 / 12)
    closing = 400 * 0.985
    # The level option pays the closing balance here because it exceeds face.
    # The guarantee values face plus the extra claim caused by the tax minimum.
    contract_death = 2.5 * closing
    guarantee_death = 100 + (contract_death - closing)
    death_weight = 0.12 * (1 - discount) / math.log1p(0.04) / 0.89
    assert result[11] == pytest.approx(0.01 * 1.5 * 500)
    assert result[15] == pytest.approx(guarantee_death * death_weight, rel=1e-12)
    assert result[16] == pytest.approx(
        contract_death * death_weight + closing * discount * 88 / 89, rel=1e-12
    )


def test_first_raise_after_valuation_in_each_case(book):
    policies = book / "policies.csv"
    pl.read_csv(policies).with_columns(
        pl.lit(0).alias("Account Value"),
        pl.lit(2000).alias("Planned Premium"),
        pl.lit(0).alias("Premium Pattern"),
        pl.lit(1).alias("Premium Frequency"),
    ).write_csv(policies)
    path = book / "cases.json"
    update(path, US_7702=CORRIDOR, Output_seriatim_cf_flag=1)
    result = run(path)
    for file in result.files:
        if file.name.endswith("_seriatim_output.csv"):
            assert pl.read_csv(file)[FLAG].to_list() == [1] * 4
    rows = pl.read_csv(book / f"output/cases/{b.CODE}_Base_output.csv")
    assert rows[FLAG][:2].to_list() == [0, 1]


def files(path, output):
    result = run(path, output=output)
    return {p.relative_to(output): p.read_bytes() for p in result.files}


@pytest.mark.parametrize("method", [CORRIDOR, CASH])
@pytest.mark.parametrize("count,small_batch,large_batch", [(4, 2, 8), (1025, 1024, 2048)])
def test_threads_and_batches(book, method, count, small_batch, large_batch):
    if count > 4:
        policies = book / "policies.csv"
        rows = pl.read_csv(policies)
        pl.concat([rows] * math.ceil(count / rows.height)).head(count).with_columns(
            pl.int_range(pl.len()).cast(pl.String).alias("Policy Number"),
        ).write_csv(policies)
    path = book / "reserves.json"
    old = numba.get_num_threads()
    try:
        numba.set_num_threads(1)
        update(path, US_7702=method, Batch_Size=small_batch)
        small = files(path, book / "small")
        summary = (book / "small/us_reserves.csv").read_text()
        assert "seven-pay test" in summary
        if method == CASH:
            assert "meet the law" in summary
        numba.set_num_threads(3)
        update(path, Batch_Size=large_batch)
        assert files(path, book / "large") == small
    finally:
        numba.set_num_threads(old)


@pytest.mark.parametrize(
    "product", [b.CODE, "US_TERM", "US_WHOLE_LIFE", "US_FIXED_ANNUITY", "US_INCOME_ANNUITY"]
)
def test_none_is_byte_identical(tmp_path, product):
    generate(tmp_path, product, 4, 209)
    for name in ("valuation", "cases", "reserves", "us_gaap"):
        path = tmp_path / f"{name}.json"
        original = files(path, tmp_path / name / "default")
        update(path, US_7702={"Method": "none"})
        assert files(path, tmp_path / name / "none") == original
