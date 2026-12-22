"""External cashflow VFA measurement and the unit plus non-unit liability identity."""

import json

import numpy as np
import polars as pl
import pytest
from test_ifrs17_settings import measurement_config, write_run

from avk.api import check, run
from avk.model.measures.ifrs17 import measurement
from avk.runs.cases import case_parameters
from avk.runs.check import run_factory
from avk.runs.compile import product_kernel
from avk.runs.ifrs17 import _measurement_names, _project_window
from avk.runs.measurement import curves
from avk.runs.valuation import kernel_label as _label


@pytest.fixture(scope="module")
def measurement_kernel(tmp_path_factory):
    folder = tmp_path_factory.mktemp("ifrs-vfa-kernel")
    path = write_run(folder, measurement_config(folder, 20))
    return product_kernel(run_factory(check(path).config).definition())


def measure(report, kernel):
    names = _measurement_names(kernel, run_factory(report.config))
    names.update(
        {name: _label(kernel, name, "mc") for name in ("gf_bel", "unit_reserve", "sum_at_risk")}
    )
    count = report.points.frame.height
    months = report.config.projection_term * 12
    grid, _, _ = _project_window(report, kernel, names, 0, count, case_parameters(None, months))
    current, locked = curves(report, report.measurement, grid, 0, count)
    return grid, current, measurement(grid, current, locked, report.measurement.ra_ratio, 0.0)


@pytest.mark.parametrize("count", [20, 1000])
def test_vfa_identity(tmp_path, count, measurement_kernel, assert_parity):
    config = measurement_config(tmp_path, count)
    report = check(write_run(tmp_path, config))
    grid, _, values = measure(report, measurement_kernel)
    assert_parity(
        tmp_path,
        {"bel_current": values["bel_current"]},
        {"bel_current": grid["unit_reserve"] + grid["gf_bel"]},
    )


def test_vfa_identity_with_each_p6b_feature(p6b_run, measurement_kernel, tmp_path, assert_parity):
    config = json.loads((p6b_run.parent / "measurement.json").read_text())
    config["Inputs"] = json.loads(p6b_run.read_text())["Inputs"]
    config["IFRS17"]["Reporting_Months"] = 1
    report = check(write_run(tmp_path, config))
    grid, _, values = measure(report, measurement_kernel)
    assert_parity(
        tmp_path,
        {"bel_current": values["bel_current"]},
        {"bel_current": grid["unit_reserve"] + grid["gf_bel"]},
    )
    np.testing.assert_array_equal(values["coverage_units"][:, 1:], grid["unit_reserve"][:, 1:])


def test_vfa_ports_and_outputs(tmp_path, measurement_kernel):
    config = measurement_config(tmp_path, 1040)
    config["IFRS17"]["Reporting_Months"] = 1
    policy_path, holdings_path = tmp_path / "policies.csv", tmp_path / "policy_funds.csv"
    policies = (
        pl.read_csv(policy_path).filter(pl.col("Policy Start Date") < "2025-12-01").head(1000)
    )
    holdings = pl.read_csv(holdings_path).filter(
        pl.col("Policy Number").is_in(policies["Policy Number"].implode())
    )
    policies.write_csv(policy_path)
    holdings.write_csv(holdings_path)
    path = write_run(tmp_path, config)
    report = check(path)
    grid, current, values = measure(report, measurement_kernel)
    discount_end = np.cumprod(1 + current[1:])
    discount_start = np.r_[1.0, discount_end[:-1]]
    expected_share = np.sum(
        grid["charges_start"][:, 1:] / discount_start + grid["charges_end"][:, 1:] / discount_end,
        axis=1,
    )
    np.testing.assert_allclose(values["entity_share"][:, 0], expected_share, rtol=1e-6, atol=1e-5)
    expected_ra = config["IFRS17"]["RA_Ratio"] * np.sum(
        grid["risk_outflows"][:, 1:] / discount_end,
        axis=1,
    )
    np.testing.assert_allclose(values["ra_current"][:, 0], expected_ra, rtol=1e-6, atol=1e-5)
    assert np.array_equal(
        values["variable_fee"],
        values["underlying_items"] - values["bel_current"] - values["ra_current"],
    )
    assert np.array_equal(values["coverage_units"][:, 1:], grid["unit_reserve"][:, 1:])
    result = run(path)
    files = {file.name: file for file in result.files}
    assert "UNIT_LINKED_Base_aggregate_output.csv" in files
    policy = pl.read_csv(files["UNIT_LINKED_IFRS17_policy_output.csv"])
    groups = pl.read_csv(files["UNIT_LINKED_IFRS17_group_output.csv"])
    assert policy["Policy_Number"].n_unique() == 1000
    assert groups["policies"].sum() == 1000


def test_coverage_units_include_insurance_service(tmp_path, measurement_kernel):
    from dataclasses import replace

    config = measurement_config(tmp_path, 20)
    report = check(write_run(tmp_path, config))
    contexts = {
        basis: context.model_copy(
            update={"params": {**context.params, "ifrs_coverage_units_basis": 1}}
        )
        for basis, context in report.contexts.items()
    }
    grid, _, values = measure(replace(report, contexts=contexts), measurement_kernel)
    np.testing.assert_allclose(
        values["coverage_units"][:, 1:],
        (grid["unit_reserve"] + grid["sum_at_risk"])[:, 1:],
        rtol=1e-6,
        atol=1e-5,
    )


def test_vfa_definition_declares_external_claim_ports():
    from avk.runs.config import RunConfig

    config = RunConfig.model_construct(run_type="IFRS17", products_to_run=("UNIT_LINKED",))
    definition = run_factory(config).definition()
    assert hasattr(definition, "measurement_claims_start")
    assert hasattr(definition, "measurement_underlying_items")
