"""Static benefits and decrements used by the non-BE and backward calculations."""

import numpy as np

from avk.model.compiler import build_ir, restrict
from avk.products.participating.formulas import Participating

from .p5_fingerprint import projections

STATIC_BONUS = (
    "rb_rate",
    "rb_open",
    "rb_vesting",
    "rb_vested",
    "interim_bonus",
    "terminal_bonus",
    "death_benefit",
    "guaranteed_benefit",
    "maturity_benefit",
    "as_bonus_cost",
)
DECREMENTS = (
    "mortality_age",
    "q_base",
    "q_annual",
    "q_monthly",
    "lapse_factor",
    "lapse_annual",
    "lapse_per_instalment",
    "pup_surrender_monthly",
    "before_paid_up_years",
    "active_begin",
    "paid_up_begin",
    "deaths_active",
    "deaths_paid_up",
    "discontinuing",
    "lapses_nv",
    "surrenders_active",
    "conversions",
    "surrenders_paid_up",
    "active_before_maturity",
    "paid_up_before_maturity",
    "maturities_active",
    "maturities_paid_up",
    "active_end",
    "paid_up_end",
    "in_force_end",
    "exits",
    "exits_cumulative",
    "decrement_identity",
    "active_share",
)


def test_mc_decrements_are_static_be_on_all_economies(tmp_path, par_kernel):
    for economy, grids in projections(tmp_path, par_kernel):
        for name in DECREMENTS:
            np.testing.assert_array_equal(
                grids.get(name, "mc").view(np.uint64),
                grids.get(name, "be").view(np.uint64),
                err_msg=f"{economy}: {name}",
            )


def test_static_bonus_columns_equal_be(par_projection, parity_rows):
    grids = par_projection(parity_rows)
    for name in STATIC_BONUS:
        np.testing.assert_array_equal(
            grids.get(name + "_static", "be").view(np.uint64),
            grids.get(name, "be").view(np.uint64),
            err_msg=name,
        )


def test_be_unit_pv_reads_no_dynamic_decrements():
    ir = build_ir(Participating, bases=Participating.BASES)
    restricted = restrict(ir, [("unit_pv", "be")])
    keys = {quantity.key for quantity in restricted.quantities if quantity.kind != "binding"}
    assert not keys.intersection((name, "be") for name in DECREMENTS)
    assert ("upv_flow_source", "be") in keys
