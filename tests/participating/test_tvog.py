import json

import numpy as np
import polars as pl
import pytest

from avk.api import par_supportability, run
from avk.esg.library import write_parquet
from avk.model.data import ScenarioSet
from avk.runs.scenarios import generate_par_scenarios

from .conftest import VALUATION, clock_rows, par_policy
from .oracle import project
from .oracle_inputs import oracle_basis, oracle_options, oracle_policy, oracle_switches
from .p2a_parity import parity_check
from .p3_diagnostics import demo_path_basis, discounted_oracle_cost, ratio_basis_value


def test_tvog_hand_case_with_noncentral_first_and_weighted_paths():
    scenarios = ScenarioSet(
        {"fund": np.zeros((2, 2))},
        ("2", "4"),
        np.array([0.25, 0.75]),
        "deterministic",
        {"central_id": "4"},
    )
    # Adverse maturity cost is 100, maturity probability 0.5, discount factor 0.8.
    step_zero = pl.DataFrame(
        {
            "Scenario": [2, 4, 4, 2],
            "Policy_Number": ["A", "B", "A", "B"],
            "cost_of_guarantee": [100.0, 60.0, 0.0, 0.0],
            "cost_of_smoothing": [20.0, 25.0, -40.0, 18.0],
            "discounted_guarantee_cost": [40.0, 12.0, 0.0, 0.0],
            "vif_before_tvog": [34.0, 55.0, 48.0, 56.0],
            "mcev_before_tvog": [40.0, 85.0, 68.0, 90.0],
            "payout_within_target": [0, 1, 1, 0],
        }
    )
    result = par_supportability(scenarios, step_zero)
    a = result.filter(pl.col("Policy_Number") == "A").row(0, named=True)
    assert a["tvog"] == 25
    assert a["tvog_discounted"] == 10
    assert a["vif_after_tvog"] == 23
    assert a["mcev_after_tvog"] == 43
    assert a["p11_guarantee_bites"]
    total = result.filter(pl.col("is_total")).row(0, named=True)
    assert total["cost_of_guarantee_worst"] == 100
    assert total["cost_of_smoothing_mean"] == pytest.approx(-1.75)
    assert total["p10_within_target"] == 2


def test_eight_paths_match_single_runs_and_oracle(par_run, par_case, tmp_path):
    path = generate_par_scenarios(par_run, tmp_path / "library.parquet")
    settings = {"Source": "parquet", "Path": str(path), "Settings": {"Measure": "deterministic"}}
    report = par_case([par_policy(), *clock_rows()], supplied=settings)
    config = report.config.model_copy(update={"batch_size": 1})
    first = tmp_path / "multi"
    run(config, output=first)
    second = tmp_path / "multi_other_batch"
    run(config.model_copy(update={"batch_size": 7}), output=second)
    name = "PARTICIPATING_supportability.csv"
    assert (first / name).read_bytes() == (second / name).read_bytes()
    result = pl.read_csv(first / name)
    by_policy = result.filter(~pl.col("IS_TOTAL"))
    one = by_policy.filter(pl.col("Policy_Number") == "CORE03")
    assert one["P11_GUARANTEE_BITES"].any()

    folder = par_run.parent / "basis"
    raw = (
        pl.read_csv(par_run.parent / "core-book.csv")
        .filter(pl.col("Policy Number") == "CORE03")
        .row(0, named=True)
    )
    policy = oracle_policy(raw, VALUATION)
    basis = demo_path_basis(oracle_basis(folder, raw, VALUATION))
    switches = oracle_switches(folder, raw)
    oracle = project(policy, basis, oracle_options(report.scenarios, 0, **switches))
    maturity = policy.term_years * 12 - policy.duration
    actual = {}
    expected = {}
    discounted = []
    for index, scenario in enumerate(oracle.scenarios):
        sid = str(scenario["scenario"])
        subset = ScenarioSet(
            {
                name: values[index : index + 1]
                for name, values in report.scenarios.variables.items()
            },
            (sid,),
            np.ones(1),
            "deterministic",
            {},
            (0,),
        )
        single_path = write_parquet(subset, tmp_path / f"path{sid}.parquet")
        cfg = json.loads(report.config._path.read_text())
        cfg["Inputs"]["Scenarios"] = {**settings, "Path": str(single_path)}
        config_path = tmp_path / f"run{sid}.json"
        config_path.write_text(json.dumps(cfg))
        destination = tmp_path / f"single{sid}"
        run(config_path, output=destination)
        single = pl.read_csv(destination / "PARTICIPATING_Base_seriatim_output.csv")
        for measure in ("guarantee", "smoothing"):
            label = f"cost_of_{measure}"
            column = f"{label}_path_{sid}"
            np.testing.assert_array_equal(by_policy[column.upper()], single[label.upper()])
            actual[column] = one[column.upper()]
            expected[column] = [float(scenario[f"{measure}_cost"])]
        path_result = project(policy, basis, oracle_options(report.scenarios, index, **switches))
        discounted.append(discounted_oracle_cost(path_result, maturity, scenario["guarantee_cost"]))
    for measure in ("guarantee", "smoothing"):
        for stat in ("mean", "worst"):
            name = f"cost_of_{measure}_{stat}"
            expected[name] = [float(oracle.bonus[f"{measure}_cost_{stat}"])]
    expected["tvog"] = [float(oracle.mcev["tvog"])]
    expected["tvog_discounted"] = [float(np.mean(discounted) - discounted[0])]
    expected["vif_after_tvog"] = [float(ratio_basis_value(oracle, policy, basis, folder))]
    expected["mcev_after_tvog"] = [
        expected["vif_after_tvog"][0] + float(oracle.mcev["adjusted_net_worth"])
    ]
    actual.update({name: one[name.upper()] for name in expected})
    tmp_path.joinpath("parity").mkdir()
    parity_check(
        tmp_path / "parity", actual, expected, dict.fromkeys(expected, "value")
    ).assert_ok()
