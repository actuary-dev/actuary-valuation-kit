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
        assert f"DECREMENTS_IN_FORCE_END_{layer}".upper() in names
        assert f"CASHFLOWS_LIABILITY_IF_{layer}".upper() in names
        assert f"CASHFLOWS_ASSET_SHARE_IF_{layer}".upper() in names
        assert f"CASHFLOWS_BONUS_COST_IF_{layer}".upper() in names
        assert f"CASHFLOWS_BONUS_FUND_COST_IF_{layer}".upper() in names
    assert "CASHFLOWS_ESTATE_BE" in names
    assert "MCEV_VIF_BEFORE_TVOG_MC" in names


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
        "RESERVE",
        "RAW_GPV",
        "RESERVE_FLOOR_CODE",
        "SV_BINDING",
        "SURRENDER_VALUE",
        "ASSET_SHARE",
        "BEL",
        "MC_LIABILITY",
        "REQUIRED_MARGIN",
        "CAPITAL_HELD",
        "TRADITIONAL_VIF",
        "PVFP",
        "FRICTIONAL_COST",
        "CRNHR",
        "VIF_BEFORE_TVOG",
        "MCEV_BEFORE_TVOG",
        "SUM_AT_RISK",
        "ANNUALISED_PREMIUM",
        "SUM_ASSURED",
        "SSV_FIRST_SPECIAL_STEP",
        "VESTED_BONUS",
        "VNB_BEFORE_TVOG",
    } <= set(seriatim.columns)
    for name in ("RESERVE_FLOOR_CODE", "SV_BINDING"):
        assert seriatim.schema[name] == pl.Int64
    assert seriatim.filter(pl.col("POLICY_MONTH") > 0)["VNB_BEFORE_TVOG"].null_count() == (
        seriatim.filter(pl.col("POLICY_MONTH") > 0).height
    )
    assert seriatim.filter(pl.col("POLICY_MONTH") == 0)["VNB_BEFORE_TVOG"].null_count() == 0
    opening = aggregate.row(0, named=True)
    assert opening["CASHFLOWS_RES_HELD_IF_RESERVING"] == pytest.approx(
        seriatim["RESERVE"].sum(), rel=0, abs=1e-5
    )
    for numerator, ratio, layer in (
        ("res_held_if", "reserve_pp", "reserving"),
        ("res_raw_if", "res_raw_pp", "reserving"),
        *(("liability_if", "liability_pp", layer) for layer in ("reserving", "BE", "MC")),
    ):
        lives = aggregate[f"DECREMENTS_IN_FORCE_END_{layer}".upper()].to_numpy()
        held = aggregate[f"CASHFLOWS_{numerator}_{layer}".upper()].to_numpy()
        expected = np.divide(held, lives, out=np.full_like(held, np.nan), where=lives > 0)
        np.testing.assert_allclose(
            aggregate[f"CASHFLOWS_{ratio}_{layer}".upper()], expected, rtol=0, atol=1e-5
        )
