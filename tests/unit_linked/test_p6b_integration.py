"""Five-state unit and general fund accounts at the valuation entry point."""

import numpy as np

from avk.assumptions.lowering import lower
from avk.model.executor import OutputRequest, project
from avk.products.registry import ProductRegistry
from avk.runs.cases import case_parameters
from avk.runs.check import check


def test_three_features_reconcile(p6b_run, projection_inputs, tmp_path, assert_parity):
    report = check(p6b_run)
    _, kernel = projection_inputs
    months = next(iter(report.scenarios.variables.values())).shape[1]
    inputs = lower(
        report.contexts, report.points, report.scenarios, kernel, case_parameters(None, months)
    )
    projection = project(kernel, inputs, OutputRequest(diagnostics=True))
    grids = dict(zip(projection.grid_columns, projection.grids[0], strict=True))
    for basis, scenario in (("reserving", "vroi"), ("be", "roi"), ("mc", "reference_forward")):

        def col(name, basis=basis):
            return grids.get(f"{name}@{basis}", grids.get(name))

        assert col("pfb_premium_outgo")[0].max() > 0
        assert col("settlement_instalment_outgo")[1].max() > 0
        assert col("vesting_commutation")[2].max() > 0
        units = (
            col("unit_reserve_A")
            + col("rpu_close_total")
            + col("dpf_close")
            + col("pfb_close_total")
            + col("stl_close_total")
        )
        np.testing.assert_array_equal(col("unit_reserve"), units)
        rate = report.scenarios.variables[scenario][0]
        cashflows = col("net_cashflows")[:, 1:]
        summation = np.sum(cashflows / np.cumprod(1 + rate[1:]), axis=1)
        reserve = col("gf_reserve_dcf")
        assert_parity(
            tmp_path,
            {
                "charges": col("charge_income"),
                "reserve_roll": reserve,
                "unit_profit": col("unit_segment_profit"),
            },
            {
                "charges": col("charges_start") + col("charges_end"),
                "reserve_roll": np.c_[(reserve[:, 1:] + cashflows) / (1 + rate[1:]), np.zeros(3)],
                "unit_profit": np.zeros((3, months)),
            },
        )
        assert_parity(
            tmp_path,
            {"opening_reserve": reserve[:, :1]},
            {"opening_reserve": summation[:, None]},
        )


def test_feature_schema_uses_default_output_names(projection_inputs):
    _, kernel = projection_inputs
    factory = ProductRegistry.default().for_code("UNIT_LINKED")
    entries = factory.output_schema("Valuation").entries
    names = [name for name, _, _ in entries]
    assert len(names) == len(set(names))
    for basis, suffix in (("reserving", "reserving"), ("be", "BE"), ("mc", "MC")):
        assert (f"DECREMENTS_LIVES_FUNDED_END_{suffix}".upper(), "F_end", basis) in entries
        assert (f"CASHFLOWS_FUNDS_SETTLEMENT_{suffix}".upper(), "stl_close_total", basis) in entries
    for output, column, basis in entries:
        assert (column, basis) in kernel.layout.keys or (column, None) in kernel.layout.keys, output
