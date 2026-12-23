import polars as pl

from avk.api import run
from avk.runs.par_sensitivities import par_sensitivities


def test_sensitivity_grid_runs_the_baseline_and_one_way_cases(par_run, par_case, tmp_path):
    path = tmp_path / "basis_rates.csv"
    rates = pl.read_csv(par_run.parent / "basis/par_bonus_rates.csv")
    rates.with_columns(
        pl.when(pl.col("field").is_in(["rate_be", "rate_reserving"]))
        .then(0.038)
        .otherwise(pl.col("value"))
        .alias("value")
    ).write_csv(path)
    report = par_case(input_paths={"par_bonus_rates": path})
    baseline = tmp_path / "base"
    run(report.config, output=baseline)
    base = pl.read_csv(baseline / "PARTICIPATING_Base_seriatim_output.csv").row(0, named=True)
    result = par_sensitivities(report.config)
    grid = result.table.filter(pl.col("sensitivity") == "bonus_rate")
    assert result.table.height == 36
    assert grid["bonus_step_bp"].to_list() == list(range(-200, 201, 25))
    assert grid["payout_ratio"].is_sorted()
    zero = grid.filter(pl.col("bonus_step_bp") == 0).row(0, named=True)
    for name in ("reserve", "bel", "payout_ratio"):
        assert zero[name] == base[name.upper()]
    crossing = grid.filter(pl.col("payout_ratio") >= zero["payout_target"])
    assert not crossing.is_empty()
    assert result.first_target_step == crossing["bonus_step_bp"][0]
    assert result.prudence_breaches == result.table.filter(pl.col("reserve") < pl.col("bel")).height
    valuation = result.table.filter(pl.col("sensitivity") == "valuation_rate").sort("movement")
    assert valuation["reserve"][0] >= valuation["reserve"][1]
    returns = result.table.filter(pl.col("sensitivity") == "investment_return").sort("movement")
    assert returns["payout_ratio"][0] > returns["payout_ratio"][1]


def test_bonus_steps_outside_valid_rates_are_reported(par_run, par_case, tmp_path):
    rates = pl.read_csv(par_run.parent / "basis/par_bonus_rates.csv").with_columns(
        pl.when(pl.col("field").is_in(["rate_be", "rate_reserving"]))
        .then(0.005)
        .otherwise(pl.col("value"))
        .alias("value")
    )
    path = tmp_path / "basis_rates.csv"
    rates.write_csv(path)
    report = par_case(input_paths={"par_bonus_rates": path})
    result = par_sensitivities(report.config)
    impossible = result.table.filter(pl.col("bonus_step_bp") < -50)
    assert impossible.height == 6
    assert impossible["payout_ratio"].null_count() == 6
    assert impossible["status"].unique().to_list() == ["rate_out_of_range"]
