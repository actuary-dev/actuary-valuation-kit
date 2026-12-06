"""Public participating valuation output and aggregation rules."""

import numpy as np
import polars as pl
import pytest

from avk.api import run
from avk.outputs.schema import CALENDAR, POLICY, STEP
from avk.products.participating.factory import ParticipatingFactory


def test_output_schema_sources_and_layers(par_kernel):
    schema = ParticipatingFactory().output_schema("Valuation")
    assert len({name for name, *_ in schema.entries}) == len(schema.entries)
    assert len({name for name, *_ in schema.seriatim}) == len(schema.seriatim)
    for _, column, basis, *_ in (*schema.entries, *schema.seriatim, *schema.keys):
        if column not in (CALENDAR, POLICY, STEP):
            assert column in par_kernel.columns or f"{column}@{basis}" in par_kernel.columns
    names = {name for name, *_ in schema.entries}
    for layer in ("reserving", "BE", "MC"):
        assert f"decrements_in_force_end_{layer}" in names
        assert f"cashflows_liability_if_{layer}" in names
        assert f"cashflows_asset_share_if_{layer}" in names
        assert f"cashflows_bonus_cost_if_{layer}" in names
        assert f"cashflows_bonus_fund_cost_if_{layer}" in names
    assert "cashflows_estate_BE" in names
    assert "MCEV_vif_before_tvog_MC" in names


def test_public_outputs_hold_opening_values_and_weighted_ratios(par_run):
    run(par_run)
    folder = par_run.parent / "output/valuation"
    seriatim = pl.read_csv(
        folder / "PARTICIPATING_Base_seriatim_output.csv", infer_schema_length=None
    )
    aggregate = pl.read_csv(
        folder / "PARTICIPATING_Base_aggregate_output.csv", infer_schema_length=None
    )
    assert seriatim.height == 20
    assert {
        "reserve",
        "raw_gpv",
        "reserve_floor_code",
        "sv_binding",
        "surrender_value",
        "asset_share",
        "bel",
        "mc_liability",
        "required_margin",
        "capital_held",
        "traditional_vif",
        "pvfp",
        "frictional_cost",
        "crnhr",
        "vif_before_tvog",
        "mcev_before_tvog",
        "sum_at_risk",
        "annualised_premium",
        "sum_assured",
        "ssv_first_special_step",
        "vested_bonus",
        "vnb_before_tvog",
    } <= set(seriatim.columns)
    for name in ("reserve_floor_code", "sv_binding"):
        assert seriatim.schema[name] == pl.Int64
    assert seriatim.filter(pl.col("policy_month") > 0)["vnb_before_tvog"].null_count() == (
        seriatim.filter(pl.col("policy_month") > 0).height
    )
    assert seriatim.filter(pl.col("policy_month") == 0)["vnb_before_tvog"].null_count() == 0
    opening = aggregate.row(0, named=True)
    assert opening["cashflows_res_held_if_reserving"] == pytest.approx(
        seriatim["reserve"].sum(), rel=0, abs=1e-5
    )
    for numerator, ratio, layer in (
        ("res_held_if", "reserve_pp", "reserving"),
        ("res_raw_if", "res_raw_pp", "reserving"),
        *(("liability_if", "liability_pp", layer) for layer in ("reserving", "BE", "MC")),
    ):
        lives = aggregate[f"decrements_in_force_end_{layer}"].to_numpy()
        held = aggregate[f"cashflows_{numerator}_{layer}"].to_numpy()
        expected = np.divide(held, lives, out=np.full_like(held, np.nan), where=lives > 0)
        np.testing.assert_allclose(
            aggregate[f"cashflows_{ratio}_{layer}"], expected, rtol=0, atol=1e-5
        )
