"""UNIT_LINKED roll-forward input and VFA movement checks."""

import json
from datetime import date

import numpy as np
import polars as pl
import pytest
from test_oracle import oracle

from avk.api import ConfigError, check, run
from avk.runs.capital_settings import discount_curve
from avk.runs.ifrs17_rollforward_settings import OPENING
from avk.testing.parity import compare

STAGES = ("new_business", "interest", "experience", "assumptions", "release")


@pytest.fixture
def rollforward_book(tmp_path):
    from avk.demo.generate import generate

    generate(tmp_path, "UNIT_LINKED", 200, 209)
    return tmp_path / "rollforward.json"


@pytest.mark.parametrize("missing", ["policies_ul", "policy_funds_ul"])
def test_rollforward_requires_both_opening_policy_sources(rollforward_book, missing):
    cfg = json.loads(rollforward_book.read_text())
    del cfg["IFRS17"]["Roll_Forward"]["Opening"]["Policy_Data"][missing]
    rollforward_book.write_text(json.dumps(cfg))
    with pytest.raises(ConfigError) as error:
        check(rollforward_book)
    assert str(error.value) == (
        "IFRS17 roll-forward: declare each opening policy source in Policy_Data only"
    )


def assert_money(tmp_path, actual, expected):
    pl.DataFrame(actual).write_parquet(tmp_path / "actual.parquet")
    pl.DataFrame(expected).write_parquet(tmp_path / "expected.parquet")
    compare(
        tmp_path / "actual.parquet",
        tmp_path / "expected.parquet",
        classes=dict.fromkeys(actual, "value"),
    ).assert_ok()


def test_opening_balances_may_keep_the_capitals_of_a_result_table(tmp_path, rollforward_book):
    path = tmp_path / "balances.csv"
    given = check(rollforward_book).case_reports[OPENING].points.frame.height
    values = ("csm", "loss_component", "ri_csm", "loss_recovery_component")
    pl.read_csv(path).rename({name: name.upper() for name in values}).write_csv(path)
    assert check(rollforward_book).case_reports[OPENING].points.frame.height == given


def test_six_month_rollforward_balances_and_service(tmp_path, rollforward_book):
    report = check(rollforward_book)
    opening = report.case_reports[OPENING]
    months = report.measurement.reporting_months
    assert months == 6
    assert report.points.frame.height == 200
    result = run(rollforward_book)
    output = next(p for p in result.files if p.name == "IFRS17_rollforward.csv")
    movement = pl.read_csv(output)
    actual = {}
    expected = {}
    for balance in ("csm", "loss_component"):
        actual[balance] = movement[f"{balance}_closing".upper()]
        expected[balance] = movement[f"{balance}_opening".upper()] + sum(
            movement[f"{balance}_{stage}".upper()] for stage in STAGES
        )
    actual["loss_release"] = movement["LOSS_COMPONENT_RELEASE"]
    before_release = expected["loss_component"] - actual["loss_release"]
    expected["loss_release"] = -before_release * movement["LOSS_RELEASE_FRACTION"]
    assert (actual["loss_release"] < 0).any()
    assert_money(tmp_path, actual, expected)
    for numerator, future, result in (
        ("PROVIDED_COVERAGE_UNITS", "FUTURE_COVERAGE_UNITS", "RELEASE_FRACTION"),
        ("RELEASED_OUTFLOWS", "FUTURE_OUTFLOWS", "LOSS_RELEASE_FRACTION"),
    ):
        total = movement[numerator] + movement[future]
        fractions = np.divide(
            movement[numerator].to_numpy(),
            total.to_numpy(),
            out=np.zeros(movement.height),
            where=total.to_numpy() > 0,
        )
        np.testing.assert_allclose(movement[result], fractions, rtol=1e-12, atol=0)
    old = movement.filter(pl.col("CSM_NEW_BUSINESS") == 0)
    curve = discount_curve(opening, "reference_forward")
    opening_growth = np.prod(1 + curve[1 : months + 1]) - 1
    assert_money(
        tmp_path,
        {"interest": old["CSM_INTEREST"]},
        {"interest": old["CSM_OPENING"] * opening_growth},
    )


def test_vfa_csm_absorbs_higher_underlying_items(tmp_path, rollforward_book):
    opening_policies = tmp_path / "opening_policies.csv"
    opening_funds = tmp_path / "opening_policy_funds.csv"
    closing_policies = tmp_path / "ifrs_policies.csv"
    closing_funds = tmp_path / "ifrs_policy_funds.csv"
    funds = pl.read_csv(opening_funds)
    one_fund = funds.group_by("Policy Number").len().filter(pl.col("len") == 1)
    opening = (
        pl.read_csv(opening_policies)
        .join(one_fund.select("Policy Number"), on="Policy Number", how="semi")
        .filter(
            (pl.col("Product Variant") == "UL_INVESTMENT_BOND")
            & (pl.col("Policy Start Date") < "2024-01-01")
            & (pl.col("Profitability Group") != 0)
        )
        .head(1)
    )
    record = opening.row(0, named=True)
    number = record["Policy Number"]
    group = {1: "no_significant_possibility", 2: "other"}[record["Profitability Group"]]
    for path in (opening_policies, opening_funds, closing_policies, closing_funds):
        pl.read_csv(path).filter(pl.col("Policy Number") == number).write_csv(path)
    balances_path = tmp_path / "balances.csv"
    pl.read_csv(balances_path).filter(
        (pl.col("portfolio") == record["Portfolio"])
        & (pl.col("cohort") == record["Issue Cohort"])
        & (pl.col("profitability") == group)
    ).with_columns(pl.lit(1e6).alias("csm")).write_csv(balances_path)
    # Keep the life in force so the experiment isolates higher fund performance.
    for name in ("mortality", "lapse_rates_ul"):
        path = tmp_path / f"basis/{name}.csv"
        pl.read_csv(path).with_columns(pl.lit(0.0).alias("value")).write_csv(path)
    basis = oracle.Basis.read(tmp_path / "basis")
    holding = pl.read_csv(opening_funds).to_dicts()
    point = oracle.Policy.prepare(record, holding, basis, date(2025, 6, 30))
    expected = oracle.ifrs_measurement(point, basis, 31 * 12, 0.08)
    fund_price = basis.funds[holding[0]["Fund Code"]]["unit_price"]
    original_units = expected["underlying_items"][6] / fund_price
    pl.read_csv(closing_funds).with_columns(pl.lit(1.10 * original_units).alias("Units")).write_csv(
        closing_funds
    )

    result = run(rollforward_book)
    prior = next(
        p
        for p in result.files
        if p.name == "UNIT_LINKED_IFRS17_policy_output.csv" and p.parent.name == "Prior assumptions"
    )
    row = pl.read_csv(prior).row(0, named=True)
    movement = pl.read_csv(next(p for p in result.files if p.name == "IFRS17_rollforward.csv"))
    prior_non_unit = row["BEL_LOCKED"] + row["RA_LOCKED"] - row["UNDERLYING_ITEMS"]
    expected_non_unit = (
        expected["bel_locked"][6] + expected["ra_locked"][6] - expected["underlying_items"][6]
    )
    assert prior_non_unit < expected_non_unit
    assert movement["CSM_EXPERIENCE"][0] > 0
    assert_money(
        tmp_path,
        {"csm_experience": movement["CSM_EXPERIENCE"]},
        {"csm_experience": [expected_non_unit - prior_non_unit]},
    )
