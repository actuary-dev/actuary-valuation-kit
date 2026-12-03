import json
import math

import numpy as np
import polars as pl
import pytest

from avk.api import check, run
from avk.demo.generate import generate
from avk.esg.library import write_parquet
from avk.model.data import ScenarioSet

VALUES = ("MCEV_pvfp_MC", "MCEV_bel_MC", "MCEV_vif_MC")


def aggregate(result):
    path = next(path for path in result.files if path.name.endswith("_aggregate_output.csv"))
    return pl.read_csv(path)


def test_ul_tvog_projects_risk_neutral_mcev_paths(tmp_path):
    from avk.api import ul_tvog

    run_file = generate(tmp_path, "UNIT_LINKED", 8, 209)
    funds = tmp_path / "basis/ul_funds.csv"
    pl.read_csv(funds).with_columns(
        pl.when(pl.col("field") == "alpha").then(0.0).otherwise(pl.col("value")).alias("value")
    ).write_csv(funds)
    assets = tmp_path / "basis/ul_asset_returns.csv"
    forwards = (
        pl.read_csv(tmp_path / "basis/interest_rates.csv")
        .filter(pl.col("field") == "reference_forward_rates")
        .select("year", pl.col("value").alias("forward"))
    )
    pl.read_csv(assets).join(forwards, on="year").select(
        "year", "field", pl.col("forward").alias("value")
    ).write_csv(assets)

    base = check(run_file).scenarios
    assert base is not None and base.measure == "deterministic"
    reference = aggregate(run(run_file, output=tmp_path / "reference"))
    variables = {name: np.repeat(values, 3, axis=0) for name, values in base.variables.items()}
    variables["ret_eq_large"][1, 1:] += 0.01
    variables["ret_eq_large"][2, 1:] -= 0.005
    scenarios = ScenarioSet(
        variables, ("2", "12", "21"), np.array([0.2, 0.5, 0.3]), "risk_neutral", {}, (1, 2, 3)
    )
    saved = write_parquet(scenarios, tmp_path / "risk-neutral.parquet")
    params = tmp_path / "basis/product_parameters.csv"
    pl.read_csv(params).with_columns(
        pl.when(pl.col("parameter") == "mc_fund_return_source")
        .then(1.0)
        .otherwise(pl.col("value"))
        .alias("value")
    ).write_csv(params)
    config = json.loads(run_file.read_text(encoding="utf-8"))
    config["Inputs"]["Scenarios"] = {
        "Source": "parquet",
        "Path": str(saved),
        "Settings": {"Measure": "risk_neutral"},
    }
    run_file.write_text(json.dumps(config), encoding="utf-8")
    report = check(run_file)
    assert report.contexts["mc"].params["mc_fund_return_source"] == 1
    paths = aggregate(run(run_file, output=tmp_path / "paths"))

    path_zero = paths.filter(pl.col("Projection_Step") == 0).sort("Scenario")
    reference_zero = reference.filter(pl.col("Projection_Step") == 0)
    assert path_zero["Scenario"].to_list() == [2, 12, 21]
    answer = ul_tvog(scenarios, paths.reverse(), reference)
    assert set(answer) == set(VALUES)
    for column in VALUES:
        first, second, third = path_zero[column]
        ce = reference_zero[column].item()
        assert first == pytest.approx(ce, rel=1e-12)
        assert len({first, second, third}) == 3
        expected = math.fsum([0.2 * first, 0.5 * second, 0.3 * third]) - ce
        assert answer[column] == pytest.approx(expected, abs=1e-8)


@pytest.mark.parametrize(
    ("ids", "ce_steps", "message"),
    [([2, 2], [0], "step 0 for every scenario"), ([2, 12], [0, 0], "one step-0 reference row")],
)
def test_ul_tvog_rejects_incomplete_or_duplicate_valuations(ids, ce_steps, message):
    from avk.api import ul_tvog

    scenarios = ScenarioSet(
        {"roi": np.zeros((2, 2))}, ("2", "12"), np.array([0.2, 0.8]), "risk_neutral", {}
    )
    paths = pl.DataFrame(
        {"Projection_Step": [0, 0], "Scenario": ids, **dict.fromkeys(VALUES, [0, 1])}
    )
    reference = pl.DataFrame({"Projection_Step": ce_steps}).with_columns(
        pl.lit(0.0).alias(column) for column in VALUES
    )
    with pytest.raises(ValueError, match=message):
        ul_tvog(scenarios, paths, reference)
