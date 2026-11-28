"""Reconcile the unit-linked stress-capital diagnostics to the scalar oracle."""

import json
from datetime import date

import polars as pl
from test_oracle import oracle
from test_stress_capital import capital_config

from avk.api import run
from avk.testing.parity import compare


def test_oracle_stress_capital(tmp_path, oracle_policies):
    config = capital_config(tmp_path, 6)
    path = tmp_path / "capital.json"
    path.write_text(json.dumps(config))
    policies, holdings = oracle_policies
    policies.write_csv(tmp_path / "policies.csv")
    holdings.write_csv(tmp_path / "policy_funds.csv")
    basis = oracle.Basis.read(tmp_path / "basis")
    valuation = date.fromisoformat(config["Valuation_Date"])
    horizon = config["Projection_Term"] * 12
    frames = []
    for row in policies.iter_rows(named=True):
        number = row["Policy Number"]
        funds = holdings.filter(pl.col("Policy Number") == number).to_dicts()
        policy = oracle.Policy.prepare(row, funds, basis, valuation)
        data = oracle.stress_capital(policy, basis, horizon)
        frames.append(
            pl.DataFrame(
                {
                    "Policy_Number": [number] * horizon,
                    "Projection_Step": range(horizon),
                    **{f"capital_{risk}": values for risk, values in data.items()},
                }
            )
        )
    expected = pl.concat(frames).sort("Policy_Number", "Projection_Step")
    expected = expected.with_columns(pl.selectors.float().fill_nan(None))
    diagnostics = tmp_path / "diagnostics"
    run(path, diagnostics=diagnostics)
    actual = pl.read_csv(
        diagnostics / "UNIT_LINKED/stress_capital.csv",
        infer_schema_length=None,
        null_values=["nan", "NaN"],
    )
    actual = actual.sort("Policy_Number", "Projection_Step").select(expected.columns)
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
