"""Participating calibration, scenario valuation and capital with actions configured."""

import json

import numpy as np
import polars as pl
import pytest

from avk.api import check, par_calibrate, run
from avk.assumptions.lowering import lower
from avk.demo.generate import generate
from avk.model.executor import OutputRequest, project
from avk.runs.cases import case_parameters
from avk.runs.par_sensitivities import par_sensitivities
from avk.runs.scenarios import generate_par_scenarios

from .conftest import par_policy
from .p2a_parity import parity_check
from .test_kernel_parity_p5 import action_rates
from .test_p5_dynamic_lapses import ACTIONS_ON


def _config(base, suffix, *, rates=None, scenarios=None):
    config = json.loads(base.read_text())
    if rates is not None:
        config["Inputs"]["Replace"]["par_bonus_rates"] = {"Path": str(rates)}
    if scenarios is not None:
        config["Inputs"]["Scenarios"] = {
            "Source": "parquet",
            "Path": str(scenarios),
            "Settings": {"Measure": "deterministic"},
        }
    path = base.with_stem(f"{base.stem}-{suffix}")
    path.write_text(json.dumps(config))
    return path


def _rates(base, *, lapses, cap=None):
    source = base.parent / "basis/par_bonus_rates.csv"
    path = base.with_name(f"rates-{lapses}-{cap}.csv")
    rates = action_rates(pl.read_csv(source), lapses=lapses)
    if cap is not None:
        rates = rates.with_columns(
            pl.when(pl.col("field") == "rule_rate_cap")
            .then(cap)
            .otherwise(pl.col("value"))
            .alias("value")
        )
    rates.write_csv(path)
    return path


def _opening(kernel, report, columns, case=None):
    months = report.config.projection_term * 12
    inputs = lower(
        report.contexts, report.points, report.scenarios, kernel, case_parameters(case, months)
    )
    return project(
        kernel, inputs, OutputRequest(slices=tuple((name, 0) for name in columns))
    ).slices


def test_calibration_ignores_actions(par_run, par_case):
    par_case([par_policy()])
    base = par_run.with_name("core.json")
    enabled = _config(base, "actions", rates=_rates(base, lapses=True))
    assert par_calibrate(base).equals(par_calibrate(enabled))


def test_sensitivity_base_reconciles_and_reports_trial_rates_outside_rule_band(
    par_run, par_case, tmp_path
):
    par_case([par_policy()])
    base = par_run.with_name("core.json")
    enabled = _config(base, "actions", rates=_rates(base, lapses=True, cap=0.04))
    output = tmp_path / "valuation"
    run(enabled, output=output)
    opening = pl.read_csv(output / "PARTICIPATING_Base_seriatim_output.csv").row(0, named=True)
    result = par_sensitivities(enabled).table
    center = result.filter(pl.col("case") == "Base").row(0, named=True)
    for column in ("reserve", "bel", "payout_ratio"):
        assert center[column] == opening[column.upper()]
    assert result.filter(pl.col("bonus_step_bp") > 25)["status"].unique().to_list() == [
        "rate_out_of_range"
    ]
    assert (
        result.filter(pl.col("sensitivity") == "investment_return")["payout_ratio"].n_unique() == 2
    )


@pytest.fixture(scope="module")
def demo_actions(tmp_path_factory):
    folder = tmp_path_factory.mktemp("par-p5-200")
    valuation = generate(folder, "PARTICIPATING", 200, 209)
    return valuation, _rates(valuation, lapses=False), _rates(valuation, lapses=True)


def test_demo_supportability_and_tvog_follow_actions(demo_actions, par_kernel, tmp_path):
    valuation, rule, both = demo_actions
    library = generate_par_scenarios(valuation, tmp_path / "paths.parquet")
    tables = {}
    for label, rates in (("off", None), ("rule", rule), ("both", both)):
        config = _config(valuation, label, rates=rates, scenarios=library)
        result = run(config, output=tmp_path / label)
        assert any(p.name == "PARTICIPATING_actions.csv" for p in result.files) == (label != "off")
        tables[label] = pl.read_csv(
            next(p for p in result.files if p.name == "PARTICIPATING_supportability.csv")
        )
        checked = check(config)
        costs = ("cost_of_guarantee", "cost_of_smoothing")
        opening = _opening(par_kernel, checked, [f"{name}@be" for name in costs])
        policies = tables[label].filter(~pl.col("IS_TOTAL"))
        actual, expected = {}, {}
        for path, sid in enumerate(checked.scenarios.ids):
            for column, name in enumerate(costs):
                key = f"{name}_path_{sid}"
                actual[key] = policies[key.upper()].to_numpy()
                expected[key] = opening[path, column]
        parity_check(tmp_path, actual, expected, dict.fromkeys(expected, "value")).assert_ok()
    off, rule, both = (
        table.filter(pl.col("IS_TOTAL")).row(0, named=True) for table in tables.values()
    )
    assert rule["TVOG"] < off["TVOG"]
    for table in tables.values():
        assert (
            tables["off"]
            .select("COST_OF_GUARANTEE_PATH_1", "COST_OF_SMOOTHING_PATH_1", "P10_WITHIN_TARGET")
            .equals(
                table.select(
                    "COST_OF_GUARANTEE_PATH_1", "COST_OF_SMOOTHING_PATH_1", "P10_WITHIN_TARGET"
                )
            )
        )
        assert table["P11_GUARANTEE_BITES"].any()
    for path in (3, 4, 5, 7):
        assert rule[f"COST_OF_GUARANTEE_PATH_{path}"] <= off[f"COST_OF_GUARANTEE_PATH_{path}"]
    (tmp_path / "tvog.json").write_text(
        json.dumps({"off": off, "rule": rule, "both": both}, indent=2)
    )


def test_ifrs17_action_cashflow_and_release_identities(
    action_paths, par_projection, parity_rows, tmp_path
):
    from .p5_fingerprint import single_path

    report = action_paths(parity_rows)
    grids = par_projection(
        report=report, fields=ACTIONS_ON, scenarios=single_path(report.scenarios, "4")
    )
    names = ("fcf", "ra_release", "service_result", "coverage_units")
    actual = dict(
        zip(names, (grids.get(key).ravel() for key in ("i17_fcf", *names[1:])), strict=True)
    )
    units = np.where(
        report.points.frame["B_coverage_unit_basis"].to_numpy()[None, :, None] == 0,
        grids.get("sa_on_death", "be") + grids.get("rb_vested", "be"),
        grids.get("maturity_benefit", "be"),
    ) * grids.get("lives_serviced", "be")
    expected = dict(
        zip(
            names,
            (
                grids.get("i17_fcf_direct").ravel(),
                grids.get("ra_charge").ravel(),
                (grids.get("ra_release") + grids.get("csm_release")).ravel(),
                units.ravel(),
            ),
            strict=True,
        )
    )
    parity_check(tmp_path, actual, expected, dict.fromkeys(expected, "value")).assert_ok()
    np.testing.assert_array_equal(grids.get("csm") * grids.get("loss_component"), 0)
    after = grids.get("policy_month") > grids.get("term_months")
    np.testing.assert_array_equal(grids.get("csm")[after], 0)
    new = report.points.frame["Duration_in_Months"].to_numpy() == 0
    np.testing.assert_allclose(
        grids.get("lrc")[:, new, 0],
        grids.get("loss_component")[:, new, 0],
        rtol=0,
        atol=1e-5,
    )


def test_stress_capital_uses_actions_and_scopes_nest(demo_actions, par_kernel, tmp_path):
    valuation, rule, both = demo_actions
    base = valuation.with_name("capital.json")
    measurements = {}
    liabilities = {}
    for label, rates in (("off", None), ("rule", rule), ("both", both)):
        config = _config(base, label, rates=rates)
        result = run(config, output=tmp_path / label)
        table = pl.read_csv(next(p for p in result.files if "seriatim_output" in p.name))
        assert (
            table["CAPITAL_DIVERSIFIED_FULL"] >= table["CAPITAL_DIVERSIFIED_NONHEDGEABLE"]
        ).all()
        assert (
            table["CAPITAL_DIVERSIFIED_NONHEDGEABLE"] >= table["CAPITAL_DIVERSIFIED_NONFINANCIAL"]
        ).all()
        measurements[label] = table.select(pl.selectors.starts_with("CAPITAL_MODULE_").sum()).row(
            0, named=True
        )
        liabilities[label] = table.select(pl.selectors.starts_with("LIABILITY_"))
        if label == "both":
            checked = check(config)
            actual, expected = {}, {}
            for case in checked.cases:
                child = checked.case_reports[case.name]
                key = f"LIABILITY_{case.name}".upper()
                actual[key] = liabilities[label][key].to_numpy()
                expected[key] = _opening(par_kernel, child, ["liability_pp@be"], case)[0, 0]
            parity_check(tmp_path, actual, expected, dict.fromkeys(expected, "value")).assert_ok()
    assert (
        measurements["rule"]["CAPITAL_MODULE_EQUITY"]
        <= measurements["off"]["CAPITAL_MODULE_EQUITY"]
    )
    assert (
        liabilities["rule"]["LIABILITY_EQUITY"].sum() < liabilities["off"]["LIABILITY_EQUITY"].sum()
    )
    assert (
        liabilities["both"]["LIABILITY_EQUITY"].sum()
        != liabilities["rule"]["LIABILITY_EQUITY"].sum()
    )
    for label in ("rule", "both"):
        assert (
            liabilities[label]
            .drop("LIABILITY_EQUITY")
            .equals(liabilities["off"].drop("LIABILITY_EQUITY"))
        )
    (tmp_path / "modules.json").write_text(json.dumps(measurements, indent=2))
