"""Issue-state UNIT_LINKED snapshots and recognition balances."""

from datetime import date

import polars as pl
import pytest
from test_ifrs17_settings import measurement_config, write_run
from test_oracle import oracle

from avk.api import InputError, check, run
from avk.runs.ifrs17 import _prepare
from avk.testing.parity import compare


@pytest.fixture
def issue_book(tmp_path):
    config = measurement_config(tmp_path, 200)
    config["IFRS17"]["Reporting_Months"] = 1
    policy_path, fund_path = tmp_path / "policies.csv", tmp_path / "policy_funds.csv"
    policies = pl.read_csv(policy_path)
    issues = policies.filter(
        (pl.col("Product Variant") == "ULIP_CLASSIC") & (pl.col("Policy Status") == 0)
    ).head(2)
    older = policies.filter(pl.col("Policy Status") == 1).head(1)
    assert issues.height == 2 and older.height == 1
    start = pl.lit("2025-12-01")
    issued = issues.with_columns(
        start.alias("Policy Start Date"),
        start.alias("Status Date"),
        start.alias("Date Of Last Premium Paid"),
        pl.format("{}-11-30", 2025 - pl.col("Age at Policy Start")).alias("Date of Birth"),
        pl.lit(2025).alias("Issue Cohort"),
        pl.lit(1).alias("Profitability Group"),
        pl.int_range(0, pl.len()).alias("Distribution Channel"),
    )
    closing = pl.concat([issued, older], how="vertical_relaxed")
    closing.write_csv(policy_path)
    holdings = pl.read_csv(fund_path).filter(
        pl.col("Policy Number").is_in(closing["Policy Number"].implode())
    )
    holdings = holdings.with_columns(
        pl.when(pl.col("Policy Number").is_in(issued["Policy Number"].implode()))
        .then(start)
        .otherwise(pl.col("Fund Entry Date"))
        .alias("Fund Entry Date")
    )
    holdings.write_csv(fund_path)
    commission_path = tmp_path / "basis/commissions_ul.csv"
    pl.read_csv(commission_path).with_columns(
        pl.col("channel").cast(pl.Float64).alias("value")
    ).write_csv(commission_path)
    return write_run(tmp_path, config), issued, older, holdings


def test_snapshot_resets_issue_state_and_keeps_fund_elections(tmp_path, issue_book):
    path, issued, _, _ = issue_book
    report = check(path)
    _, _, _, [(issue, snapshot, _)] = _prepare(report, tmp_path)[0]
    assert issue == date(2025, 12, 1)
    assert snapshot.config.valuation_date == date(2025, 11, 30)
    points = snapshot.points.frame
    assert points["Policy_Number"].equals(issued["Policy Number"])
    for name in (
        "Duration_in_Months",
        "Policy_Status",
        "Premiums_Paid_To_Date",
        "Instalments_Paid",
        "FV_Sum_Current_Year",
        "Paid_Up_Sum_Assured",
        "DPF_Value",
        *(f"Fund_{k}_Value" for k in range(1, 6)),
    ):
        assert points[name].to_list() == [0, 0], name
    allocations = [f"Fund_{k}_Allocation" for k in range(1, 6)]
    assert points.select(allocations).equals(report.points.frame.head(2).select(allocations))


def test_recognition_balances_match_scalar_issue_cashflows(tmp_path, issue_book):
    path, issued, older, holdings = issue_book
    result = run(path)
    files = {p.name: p for p in result.files}
    actual = pl.read_csv(files["UNIT_LINKED_IFRS17_policy_output.csv"])
    basis = oracle.Basis.read(tmp_path / "basis")
    horizon = 12 * check(path).config.projection_term
    expected = []
    for row in issued.to_dicts():
        number = row["Policy Number"]
        funds = holdings.filter(pl.col("Policy Number") == number).to_dicts()
        point = oracle.Policy.prepare(
            {
                **row,
                **dict.fromkeys(
                    (
                        "Premiums Paid To Date",
                        "Instalments Paid",
                        "Premium Allocation Charges To Date",
                        "Policy Administration Charges To Date",
                        "Mortality Charges To Date",
                        "Withdrawals Current Policy Year",
                        "Withdrawals Previous Policy Year",
                        "Fund Value Sum Current Policy Year",
                    ),
                    0,
                ),
            },
            [{**fund, "Units": 0} for fund in funds],
            basis,
            date(2025, 11, 30),
        )
        values = oracle.ifrs_measurement(point, basis, horizon, 0.08)
        assert values["underlying_items"][0] == 0
        assert values["premiums"][1] == point.instalment
        assert values["acquisition"][1] > 0
        bel, ra = values["bel_current"][0], values["ra_current"][0]
        csm = max(values["variable_fee"][0], 0.0)
        rate = (1 + basis.rates[oracle.RATE_FIELDS["reference_forward"]][0]) ** (1 / 12) - 1
        expected.append((number, bel, ra, csm, max(bel + ra, 0.0), csm * rate))
    names = [
        "Policy_Number",
        "recognition_bel",
        "recognition_ra",
        "csm_at_recognition",
        "loss_component",
        "csm_interest",
    ]
    pl.DataFrame(expected, schema=names, orient="row").sort("Policy_Number").write_parquet(
        tmp_path / "expected.parquet"
    )
    got = actual.filter(pl.col("recognised_new_business"))
    got.select(names).sort("Policy_Number").write_parquet(tmp_path / "actual.parquet")
    compare(
        tmp_path / "actual.parquet",
        tmp_path / "expected.parquet",
        classes={"Policy_Number": "identifier", **dict.fromkeys(names[1:], "value")},
    ).assert_ok()
    assert got["profitability"].to_list() == ["no_significant_possibility", "onerous"]
    assert got["csm_at_recognition"][0] > 0
    assert got["loss_component"][1] > 0
    assert (
        actual.filter(pl.col("Policy_Number") == older["Policy Number"][0])["recognition_fcf"][0]
        == 0
    )


def test_ordinary_measurement_rejects_a_future_issue(tmp_path, issue_book):
    path, _, _, _ = issue_book
    policy_path = tmp_path / "policies.csv"
    policies = pl.read_csv(policy_path)
    policies.with_columns(
        pl.when(pl.int_range(0, pl.len()) == 0)
        .then(pl.lit("2026-01-01"))
        .otherwise(pl.col(name))
        .alias(name)
        for name in ("Policy Start Date", "Status Date")
    ).write_csv(policy_path)
    with pytest.raises(InputError, match="dates must satisfy"):
        check(path)
