"""Market-consistent value, capital identities and residual-risk runoff."""

import numpy as np
import polars as pl
import pytest

from avk.runtime.errors import AvkError

from .p2a_parity import parity_check
from .test_par_fund import biting_guarantee
from .test_reserve import changed_parameter


def test_mcev_capital_identity_and_direct_build(par_projection, parity_rows, tmp_path):
    grids = par_projection(parity_rows)

    def opening(name):
        return grids.get(name)[..., 0].ravel()

    terminal = (grids.get("mcev_capital") * grids.get("mc_v"))[..., -1].ravel()
    capital_identity = (
        opening("anw")
        + opening("pv_capital_movements")
        - opening("pv_capital_rf_return")
        - terminal
    )
    component = opening("anw") + opening("pvfp") - opening("frictional_cost") - terminal
    parity_check(
        tmp_path,
        {"capital_identity": capital_identity, "direct_value": opening("direct_value")},
        {"capital_identity": np.zeros_like(terminal), "direct_value": component},
        {"capital_identity": "value", "direct_value": "value"},
    ).assert_ok()
    assert np.all(opening("frictional_cost") >= -0.005)


def test_nonhedgeable_capital_runs_off_on_driver(par_projection, par_case, parity_rows):
    report = par_case(parity_rows)
    grids = par_projection(report=report)
    ratio = report.contexts["be"].params["nh_capital_ratio"]
    assert ratio > 0
    requirement = grids.get("nh_requirement")
    np.testing.assert_allclose(requirement, ratio * grids.get("nh_driver"), atol=1e-5, rtol=0)
    np.testing.assert_allclose(
        requirement[..., 1], grids.get("nh_capital_t1")[..., 1], atol=1e-5, rtol=0
    )

    for basis in report.contexts:
        report = changed_parameter(report, basis, "nh_capital_flat", 25_000.0)
        report = changed_parameter(report, basis, "nh_capital_ratio", 0.0)
    flat = par_projection(report=report)
    driver = flat.get("nh_driver")
    np.testing.assert_allclose(
        flat.get("nh_requirement"), 25_000 * driver / driver[..., 1:2], atol=1e-5, rtol=0
    )


@pytest.mark.parametrize("name", ["nh_capital_flat", "nh_capital_ratio"])
def test_nh_capital_parameters_reject_negative_values(par_case, par_run, tmp_path, name):
    table = pl.read_csv(par_run.parent / "basis/product_parameters.csv")
    table = table.with_columns(
        pl.when((pl.col("product") == "PARTICIPATING") & (pl.col("parameter") == name))
        .then(-1.0)
        .otherwise(pl.col("value"))
        .alias("value")
    )
    path = tmp_path / "product_parameters.csv"
    table.write_csv(path)
    with pytest.raises(AvkError, match=f"{name} must be nonnegative"):
        par_case(input_paths={"product_parameters": path})


def test_vnb_only_measured_at_issue(par_projection, parity_rows):
    grids = par_projection(parity_rows)
    at_issue = grids.get("policy_month")[..., 0] == 0
    assert np.any(at_issue) and np.any(~at_issue)
    expected = np.where(
        at_issue,
        grids.get("vif_before_tvog")[..., 0] - grids.get("reserve_pp")[..., 0],
        0,
    )
    np.testing.assert_array_equal(grids.get("vnb_before_tvog")[..., 0], expected)


def test_market_consistent_transfer_bears_the_guarantee_with_switch_off(par_projection, par_case):
    report = par_case([biting_guarantee()])
    base = par_projection(report=report)
    shareholder = par_projection(report=report, fields={"B_estate_absorbs": 0.0})
    mat = np.flatnonzero(base("maturity")).item()
    expected = (
        base("as_q_maturity", "mc")[mat]
        * max(0, base("as_guarantee", "mc")[mat] - base("as_claim", "mc")[mat])
        * base("mc_in_force")[mat - 1]
    )
    assert expected > 0
    assert shareholder("mc_guarantee_cost")[mat] == pytest.approx(expected, rel=0, abs=1e-5)
    assert base("mcev_transfer")[mat] - shareholder("mcev_transfer")[mat] == pytest.approx(
        expected, rel=0, abs=1e-5
    )
