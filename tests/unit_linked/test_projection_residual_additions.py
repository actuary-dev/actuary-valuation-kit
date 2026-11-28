import numpy as np
import pytest

from avk.products.unit_linked.formulas import UnitLinked
from avk.products.unit_linked.illustration import Gross, project
from avk.runs.check import check
from avk.runs.compile import product_kernel
from avk.runs.ul_compliance import case_from_row


@pytest.fixture(scope="module")
def projection_inputs(breach_run):
    return check(breach_run), product_kernel(UnitLinked)


def test_projection_credits_p3_residual_after_charges(ul_projection, projection_inputs):
    report, _ = projection_inputs
    model, frame = ul_projection(5)
    row = frame.row(0, named=True)
    case = case_from_row(row, report.tables)
    simulated = project(case, Gross.of(0.04), risk_charges=False, residual=True)
    expected = simulated.residual[row["Duration_in_Months"] :]
    assert expected.any()
    for basis in ("reserving", "be", "mc"):
        data = model[basis]
        credit = data("residual_additions")
        assert credit[0] == 0
        np.testing.assert_allclose(
            credit[1 : len(expected) + 1],
            expected * data("A_begin")[1 : len(expected) + 1],
            rtol=1e-12,
            atol=1e-10,
        )
        assert not credit[len(expected) + 1 :].any()
        credited = np.flatnonzero(credit)
        np.testing.assert_allclose(
            data("fund_1_close")[credited],
            (data("fund_1_grown") - data("fund_1_fmc"))[credited]
            + credit[credited] / data("A_begin")[credited],
            rtol=1e-12,
        )
        np.testing.assert_allclose(data("unit_segment_profit"), 0, atol=1e-8)
        net = (
            data("acquisition_cost")
            + data("expense_outgo")
            + data("claim_expenses")
            + data("non_unit_benefit_outgo")
            + credit
            - data("charge_income")
            - data("interest_on_cashflows")
        )
        np.testing.assert_allclose(data("net_cashflows"), net, rtol=1e-12, atol=1e-8)


@pytest.mark.parametrize("overrides", [{"V_riy_additions_on": 0}, {"Duration_in_Months": 180}])
def test_projection_respects_residual_switch_and_valuation_settlement(ul_projection, overrides):
    model, _ = ul_projection(5, **overrides)
    for basis in ("reserving", "be", "mc"):
        assert not model[basis]("residual_additions").any()


def test_projection_allocates_residual_by_premium_weights(ul_projection):
    model, _ = ul_projection(5, Fund_1_Allocation=0.25, Fund_2_Allocation=0.75)
    data = model["be"]
    per_life = data("residual_addition_pp")
    assert per_life.any()
    np.testing.assert_allclose(data("fund_1_residual_addition"), 0.25 * per_life, rtol=1e-12)
    np.testing.assert_allclose(data("fund_2_residual_addition"), 0.75 * per_life, rtol=1e-12)
