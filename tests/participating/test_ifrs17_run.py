"""Public VFA run and its opening and grouping contracts."""

import json

import numpy as np
import polars as pl

from avk.api import check, run
from avk.demo.participating import IFRS17_SETTINGS
from avk.runs.ifrs17_rollforward_settings import OPENING

from .conftest import frame, par_policy, policy
from .oracle import group_inputs
from .p2a_parity import parity_check

BUCKETS = {
    "onerous": (0, "onerous"),
    "low_risk": (1, "no_significant_possibility"),
    "remainder": (2, "other"),
}


def measurement_config(par_run, rows):
    config = json.loads(par_run.read_text())
    inputs = config["Inputs"]["Replace"]
    policies = par_run.with_name("measurement-book.csv")
    frame(rows).write_csv(policies)
    inputs["policies_par"] = {"Path": str(policies)}
    config["Run_Type"] = "IFRS17"
    config["IFRS17"] = IFRS17_SETTINGS
    path = par_run.with_name("measurement-test.json")
    path.write_text(json.dumps(config))
    return path


def live_group_rows(rows, results):
    return [
        {
            **row,
            "Issue Cohort": result.ifrs17["cohort"],
            "Profitability Group": BUCKETS[result.ifrs17["bucket"]][0],
        }
        for row, result in zip(rows, results, strict=True)
    ]


def compare_live_groups(groups, results, tmp_path):
    expected = pl.DataFrame(
        (
            {"cohort": cohort, "profitability": BUCKETS[bucket][1], **values}
            for (cohort, bucket), values in group_inputs(results).items()
        ),
        schema_overrides={"csm": pl.Float64, "loss": pl.Float64},
    ).sort("cohort", "profitability")
    actual = groups.sort("cohort", "profitability").select(
        "cohort",
        "profitability",
        pl.col("POLICIES").alias("count"),
        (-pl.col("RECOGNITION_FCF")).alias("recognition_margin"),
        pl.col("CSM_AT_RECOGNITION").alias("csm"),
        pl.col("LOSS_COMPONENT").alias("loss"),
    )
    classes = dict.fromkeys(actual.columns, "value")
    classes.update(dict.fromkeys(("cohort", "profitability", "count"), "identifier"))
    parity_check(
        tmp_path, actual.to_dict(), expected.select(actual.columns).to_dict(), classes
    ).assert_ok()
    return {name: float((actual[name] - expected[name]).abs().max()) for name in ("csm", "loss")}


def test_ifrs17_run_uses_the_live_opening_values(par_run, par_projection, parity_rows):
    projection = par_projection(parity_rows)
    result = run(measurement_config(par_run, parity_rows))
    assert any("transition simplification" in note for note in result.notes)
    policies = pl.read_csv(next(path for path in result.files if "policy_output" in path.name))
    groups = pl.read_csv(next(path for path in result.files if "group_output" in path.name))
    for output, source in (
        ("bel_current", "i17_fcf"),
        ("ra_current", "risk_adjustment"),
        ("csm_at_recognition", "csm"),
        ("loss_component", "loss_component"),
    ):
        np.testing.assert_allclose(
            policies[output.upper()].to_numpy(), projection.get(source)[0, :, 0], rtol=0, atol=1e-5
        )
    expected = policies.group_by("portfolio", "cohort", "profitability").agg(
        pl.len().alias("POLICIES"), pl.col("RECOGNITION_FCF").sum()
    )
    keys = ["portfolio", "cohort", "profitability"]
    joined = groups.join(expected, on=keys, suffix="_expected")
    assert joined.height == groups.height == expected.height
    np.testing.assert_array_equal(joined["POLICIES"], joined["POLICIES_expected"])
    loss = joined["RECOGNITION_FCF_expected"].to_numpy()
    np.testing.assert_allclose(
        joined["CSM_AT_RECOGNITION"], np.maximum(0, -loss), atol=1e-5, rtol=0
    )
    np.testing.assert_allclose(joined["LOSS_COMPONENT"], np.maximum(0, loss), atol=1e-5, rtol=0)


def test_rollforward_accretes_opening_csm_at_the_fund_return(par_run, tmp_path):
    old = policy("HELD")
    new = par_policy("ISSUED", **{"Annualised Premium": 500_000.0})
    path = measurement_config(par_run, [old, new])
    opening = tmp_path / "opening.csv"
    frame([{**old, "Valuation Date": "2025-11-30"}]).write_csv(opening)
    balances = tmp_path / "balances.csv"
    pl.DataFrame(
        {
            "Product": ["PARTICIPATING"],
            "portfolio": ["PAR"],
            "cohort": ["2015"],
            "profitability": ["no_significant_possibility"],
            "csm": [100_000.0],
            "loss_component": [0.0],
            "ri_csm": [0.0],
            "loss_recovery_component": [0.0],
        }
    ).write_csv(balances)
    config = json.loads(path.read_text())
    config["Inputs"]["Replace"]["opening_balances"] = {"Path": str(balances)}
    config["IFRS17"]["Roll_Forward"] = {
        "Opening": {
            "Valuation_Date": "2025-11-30",
            "Policy_Data": {"policies_par": {"Path": str(opening)}},
        },
        "Opening_Balances": "opening_balances",
    }
    path.write_text(json.dumps(config))
    report = check(path)
    fund_return = report.case_reports[OPENING].scenarios.variables["par_fund_return"][0, 1]
    result = run(path, output=tmp_path / "rollforward")
    table = pl.read_csv(next(p for p in result.files if p.name == "IFRS17_rollforward.csv"))
    held = table.filter(pl.col("cohort") == 2015)
    assert held.height == 1
    np.testing.assert_allclose(held["CSM_INTEREST"], 100_000 * fund_return, rtol=0, atol=1e-5)
    issued = table.filter(pl.col("cohort") == 2025)
    assert issued.height == 1
    assert issued["CSM_NEW_BUSINESS"].item() > 0
