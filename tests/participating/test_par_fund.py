"""Participating fund assets, estate, surplus attribution and guarantee incidence."""

import numpy as np
import polars as pl

from .conftest import par_policy
from .p2a_parity import parity_check


def check_fund_identity(grids, tmp_path):
    assets = grids.get("fund_assets")
    liabilities = grids.get("asset_shares_if") + grids.get("estate")
    parity_check(
        tmp_path,
        {"fund_assets": assets.ravel()},
        {"fund_assets": liabilities.ravel()},
        {"fund_assets": "value"},
    ).assert_ok()
    np.testing.assert_allclose(assets.sum(axis=1), liabilities.sum(axis=1), atol=1e-5, rtol=0)


def test_fund_identity_surplus_and_distribution(par_projection, parity_rows, tmp_path):
    grids = par_projection(parity_rows)
    check_fund_identity(grids, tmp_path)
    np.testing.assert_allclose(
        grids.get("sh_transfer_fund"), grids.get("ph_distribution") / 9, rtol=1e-12, atol=0
    )
    residual = grids.get("surplus_residual")
    surplus = grids.get("surplus_arising")
    ratio = np.sum(np.abs(residual), axis=-1) / np.maximum(1, np.sum(np.abs(surplus), axis=-1))
    aggregate = np.sum(np.abs(residual.sum(axis=1))) / max(1, np.sum(np.abs(surplus.sum(axis=1))))
    print(f"P8 largest policy ratio {ratio.max():.8g}, aggregate {aggregate:.8g}")
    assert np.all(ratio < 0.02)
    assert aggregate < 0.02


def test_opening_and_minimum_public_demo_estate(par_projection, par_run, par_case):
    rows = pl.read_csv(par_run.parent / "policies.csv", infer_schema_length=None).to_dicts()
    report = par_case(rows)
    grids = par_projection(report=report)
    params = report.contexts["be"].params
    expected = (
        params["opening_estate_per_policy"]
        + params["opening_estate_pct_reserve"] * grids.get("res_held_if")[..., 0]
    )
    np.testing.assert_array_equal(grids.get("estate")[..., 0], expected)
    minimum = grids.get("estate").sum(axis=1).min()
    print(f"P9 minimum aggregate estate {minimum:.8g}")
    assert minimum >= 0


def biting_guarantee():
    return par_policy(start="2006-12-31", **{"Opening Asset Share": 0.0})


def test_shareholder_funds_maturity_guarantee(par_projection, par_case, tmp_path):
    report = par_case([biting_guarantee()])
    default = par_projection(report=report)
    explicit = par_projection(report=report, fields={"B_estate_absorbs": 1.0})
    shareholder = par_projection(report=report, fields={"B_estate_absorbs": 0.0})
    for name, value in default.columns.items():
        np.testing.assert_array_equal(value, explicit.columns[name])
    mat = np.flatnonzero(default("maturity")).item()
    cost = default("as_q_maturity", "be")[mat] * max(
        0, default("as_guarantee", "be")[mat] - default("as_claim", "be")[mat]
    )
    assert cost > 0
    np.testing.assert_allclose(
        default("estate_absorbed_pp")[mat] - shareholder("estate_absorbed_pp")[mat],
        cost,
        rtol=0,
        atol=1e-5,
    )
    cash = cost * default("pf_in_force")[mat - 1]
    assert shareholder("shareholder_guarantee_cost")[mat] == cash
    closing_cash = cash * (
        1 + default("pf_return")[mat] * (1 - report.contexts["be"].params["tax_rate"])
    )
    for name in ("estate", "fund_assets"):
        np.testing.assert_allclose(
            shareholder(name)[mat] - default(name)[mat], closing_cash, rtol=0, atol=1e-5
        )
    check_fund_identity(shareholder, tmp_path)


def test_higher_bonus_raises_reserve_and_reduces_estate(par_projection, par_case):
    row = par_policy(
        start="2015-12-31",
        **{
            "Premium Payment Term (Years)": 10,
            "Opening Asset Share": 0.0,
            "Sum Assured": 5_000_000.0,
        },
    )
    report = par_case([row])
    base = par_projection(report=report)
    fields = {
        name: report.points.frame[name][0] + 0.02 for name in ("B_rate_be", "B_rate_reserving")
    }
    higher = par_projection(report=report, fields=fields)
    assert higher("reserve_pp")[0] > base("reserve_pp")[0]
    mat = np.flatnonzero(base("maturity")).item()
    assert higher("estate")[mat] < base("estate")[mat]
