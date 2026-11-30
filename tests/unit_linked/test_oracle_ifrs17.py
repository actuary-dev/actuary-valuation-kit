"""Reconcile the cashflow measurement on in-force contracts to the scalar oracle."""

from datetime import date

import polars as pl
from test_ifrs17_settings import measurement_config, write_run
from test_oracle import oracle

from avk.api import run
from avk.testing.parity import compare


def test_oracle_in_force_vfa_excludes_residual_credits_from_external_cashflows(
    tmp_path, oracle_policies
):
    policies, holdings = oracle_policies
    config = measurement_config(tmp_path, policies.height)
    policies.write_csv(tmp_path / "policies.csv")
    holdings.write_csv(tmp_path / "policy_funds.csv")
    caps = tmp_path / "basis/ul_riy_caps.csv"
    pl.read_csv(caps).with_columns(
        pl.when((pl.col("year") == 11) & (pl.col("key") == 0))
        .then(0.01)
        .otherwise(pl.col("value"))
        .alias("value")
    ).write_csv(caps)
    basis = oracle.Basis.read(tmp_path / "basis")
    valuation = date.fromisoformat(config["Valuation_Date"])
    horizon = config["Projection_Term"] * 12
    frames = []
    for row in policies.iter_rows(named=True):
        number = row["Policy Number"]
        funds = holdings.filter(pl.col("Policy Number") == number).to_dicts()
        point = oracle.Policy.prepare(row, funds, basis, valuation)
        if number == "O1":
            credits = oracle.residual_credits(point, basis)
            assert any(
                12 * year > point.duration and amount > 0 for year, amount in credits.items()
            )
        data = oracle.ifrs_measurement(point, basis, horizon, config["IFRS17"]["RA_Ratio"])
        frames.append(
            pl.DataFrame(
                {
                    "Policy_Number": [number] * horizon,
                    "Projection_Step": range(horizon),
                    **data,
                }
            )
        )
    expected = pl.concat(frames).sort("Policy_Number", "Projection_Step")
    run(write_run(tmp_path, config), diagnostics=tmp_path / "diagnostics")
    actual = (
        pl.read_csv(tmp_path / "diagnostics/Base/ifrs17.csv", infer_schema_length=None)
        .sort("Policy_Number", "Projection_Step")
        .select(expected.columns)
    )
    actual.write_parquet(tmp_path / "actual.parquet")
    expected.write_parquet(tmp_path / "expected.parquet")
    compare(
        tmp_path / "actual.parquet",
        tmp_path / "expected.parquet",
        classes={
            "Policy_Number": "identifier",
            "Projection_Step": "identifier",
            **dict.fromkeys(expected.columns[2:], "value"),
        },
    ).assert_ok()
