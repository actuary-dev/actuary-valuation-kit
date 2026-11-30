"""Independent scalar reconciliation for all three enabled variants."""

import json
from datetime import date

import polars as pl
from test_ifrs17_settings import write_run
from test_oracle import oracle, oracle_frame

from avk.api import run
from avk.products.registry import ProductRegistry
from avk.testing.parity import compare


def test_p6b_oracle_every_output_column(p6b_run, tmp_path):
    folder = p6b_run.parent
    variants = folder / "basis/ul_variants.csv"
    pl.read_csv(variants).with_columns(
        pl.when(
            (pl.col("key") == "ULIP_SETTLEMENT")
            & pl.col("field").is_in(["settlement_frequency", "settlement_instalments"])
        )
        .then(4.0)
        .otherwise(pl.col("value"))
        .alias("value")
    ).write_csv(variants)
    config = json.loads(p6b_run.read_text())
    config["Output_seriatim_cf_flag"] = 1
    p6b_run.write_text(json.dumps(config))
    run(p6b_run)
    detail = pl.read_csv(folder / "output/valuation/UNIT_LINKED_Base_output.csv")
    horizon = detail["Projection_Step"].max() + 1
    basis = oracle.Basis.read(folder / "basis")
    valuation = date.fromisoformat(config["Valuation_Date"])
    holdings = pl.read_csv(folder / "policy_funds.csv")
    policies = {}
    for row in pl.read_csv(folder / "policies.csv").iter_rows(named=True):
        number = row["Policy Number"]
        funds = holdings.filter(pl.col("Policy Number") == number).to_dicts()
        policies[number] = oracle.Policy.prepare(row, funds, basis, valuation)
    results = {n: oracle.project(p, basis, horizon) for n, p in policies.items()}
    schema = ProductRegistry.default().for_code("UNIT_LINKED").output_schema("Valuation")
    expected = oracle_frame(detail, results, schema)
    assert max(results["PFB"]["be"]["pfb_premium_outgo"]) > 0
    assert max(results["PENSION"]["be"]["maturity_guarantee_A"]) > 0
    assert [
        i
        for i, payout in enumerate(results["SETTLE"]["be"]["settlement_instalment_outgo"])
        if payout
    ] == [1, 4, 7, 10]
    check_tables(tmp_path, detail.select(expected.columns), expected)

    measurement = json.loads((folder / "measurement.json").read_text())
    measurement["Inputs"] = config["Inputs"]
    measurement["IFRS17"]["Reporting_Months"] = 1
    run(write_run(folder, measurement), diagnostics=folder / "diagnostics")
    expected = pl.concat(
        [
            pl.DataFrame(
                {
                    "Policy_Number": [number] * horizon,
                    "Projection_Step": range(horizon),
                    **oracle.ifrs_measurement(
                        policy, basis, horizon, measurement["IFRS17"]["RA_Ratio"]
                    ),
                }
            )
            for number, policy in policies.items()
        ]
    ).sort("Policy_Number", "Projection_Step")
    actual = pl.read_csv(folder / "diagnostics/Base/ifrs17.csv").sort(
        "Policy_Number", "Projection_Step"
    )
    check_tables(tmp_path, actual.select(expected.columns), expected)


def check_tables(tmp_path, actual, expected):
    candidate, golden = tmp_path / "candidate.parquet", tmp_path / "oracle.parquet"
    actual.write_parquet(candidate)
    expected.write_parquet(golden)
    classes = {
        name: "decrement" if name.startswith("decrements_") else "value"
        for name in expected.columns[2:]
    }
    compare(
        candidate,
        golden,
        classes={
            "Policy_Number": "identifier",
            "Projection_Step": "identifier",
            **classes,
        },
    ).assert_ok()
