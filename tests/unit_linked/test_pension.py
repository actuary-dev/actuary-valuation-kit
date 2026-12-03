"""Pension decrements, vesting benefits and reserve-based capital."""

import numpy as np
import pytest

from avk.products.unit_linked.bindings import ASSET_CLASSES

BASES = ("reserving", "be", "mc")
PENSION = dict(
    V_pension_on=1,
    V_pension_commutation_fraction=0.3,
    V_rpu_mode=1,
    V_pw_allowed=0,
    V_gmmb_on=1,
    V_gmmb_premium_multiple=3,
)


def test_pension_cessation_keeps_paid_up_units_in_force(ul_projection):
    model, _ = ul_projection(0, Duration_in_Months=60, **PENSION)
    for basis in BASES:
        data = model[basis]
        assert data("w_surrender")[1] > 0
        assert data("surrenders_A")[1] == 0
        assert data("cessations_A")[1] == data("to_rpu")[1] > 0
        assert data("R_end")[1] > 0
        assert not data("surrenders_R").any()
        assert not data("surrender_unit_A").any()
        assert not data("surrender_unit_R").any()


def test_pension_lockin_discontinuances_are_released(ul_projection):
    model, _ = ul_projection(0, Duration_in_Months=58, **PENSION)
    for basis in BASES:
        data = model[basis]
        assert data("surrenders_A")[1] > 0
        assert data("to_dpf")[1] > 0
        assert data("lockin_exits_D")[2] > 0
        assert data("dpf_lockin_paid")[2] > 0
        assert data("D_end")[2] == 0


def test_pension_death_floor_and_vesting_split(ul_projection):
    model, _ = ul_projection(
        0,
        Duration_in_Months=70,
        Policy_Term=6,
        Premium_Payment_Term=6,
        Sum_Assured=0,
        **PENSION,
    )
    for basis in BASES:
        data = model[basis]
        assert data("death_unit_A")[1] + data("death_non_unit_A")[1] == pytest.approx(
            data("deaths_A")[1] * max(data("fund_close_total")[1], data("floor_db")[1])
        )
        assert data("maturity_guarantee_A")[2] > 0
        vesting = (
            data("maturity_unit_A")
            + data("maturity_unit_R")
            + data("maturity_guarantee_A")
            + data("maturity_guarantee_R")
            + data("return_of_charges")
            + data("highest_nav_cost")
        )
        np.testing.assert_array_equal(data("vesting_benefit"), vesting)
        np.testing.assert_array_equal(
            data("vesting_commutation") + data("annuity_purchase"), vesting
        )
        assert data("vesting_commutation")[2] == pytest.approx(0.3 * vesting[2])


def test_vesting_split_adds_back_at_rounding_boundary(ul_projection):
    proceeds = 63.065868663660716
    model, _ = ul_projection(
        0,
        Duration_in_Months=120,
        Policy_Term=10,
        Fund_1_Value=proceeds,
        Fund_1_FMC=0,
        Fund_1_Alpha=0,
        **(PENSION | {"V_pension_commutation_fraction": 0.49, "V_gmmb_premium_multiple": 0}),
        **{f"Fund_1_W_{asset}": 0 for asset in ASSET_CLASSES},
    )
    data = model["be"]
    assert data("vesting_benefit")[1] == proceeds
    assert data("vesting_commutation")[1] + data("annuity_purchase")[1] == proceeds


@pytest.mark.parametrize("guaranteed", [0, 1])
def test_pension_has_no_sar_capital(ul_projection, guaranteed):
    fields = PENSION | {"V_gmmb_on": guaranteed, "V_lock_in_months": 60, "Duration_in_Months": 24}
    nonpension, _ = ul_projection(0, **(fields | {"V_pension_on": 0}))
    pension, _ = ul_projection(0, **fields)
    for basis in BASES:
        base, result = nonpension[basis], pension[basis]
        # The no-guarantee case exercises the formula with the pension flag in
        # isolation. Normal model-point preparation rejects that combination.
        assert base("part2_sm")[1] > 0
        assert result("sar_capital_factor")[1] == result("part2_sm")[1] == 0
        assert result("reserve_capital_factor")[1] == base("reserve_capital_factor")[1]
        assert result("part1_sm")[1] == pytest.approx(
            result("reserve_capital_factor")[1]
            * (result("unit_reserve")[1] + result("capital_reserves")[1])
            * pension.params(basis)["target_capital_ratio"]
        )
