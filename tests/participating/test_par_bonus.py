"""Checks for participating bonus vesting, guarantee and benefit timing."""

import numpy as np
import polars as pl
import pytest

from avk.demo.participating import BONUS_RATES
from avk.runtime.errors import AvkError

from .conftest import clock_rows, par_policy

BASES = ("reserving", "be", "mc")
DEMO_RATES = BONUS_RATES["PAR_ENDOWMENT"]


def test_compound_bonus_and_maturity_benefit(par_projection):
    rows = clock_rows()
    grids = par_projection(rows)
    for basis, annual_rate in ((layer, DEMO_RATES[f"rate_{layer}"]) for layer in BASES):
        vested = grids.get("rb_vested", basis)
        closed = grids.get("rb_closed_form", basis)
        np.testing.assert_allclose(vested, closed, atol=1e-5, rtol=0)
        assert np.all(np.diff(vested, axis=-1) >= 0)
        expected = 1_000_000 * ((1 + annual_rate) ** 20 - 1)
        assert grids("rb_vested", basis)[240] == pytest.approx(expected, rel=0, abs=1e-5)
        for policy, row in enumerate(rows):
            maturity = np.flatnonzero(grids("maturity", policy=policy)).item()
            benefit = grids("maturity_benefit", basis, policy=policy)
            assert np.flatnonzero(benefit).tolist() == [maturity]
            assert benefit[maturity] == (
                row["Sum Assured"]
                + vested[0, policy, maturity]
                + grids("terminal_bonus", basis, policy=policy)[maturity]
            )
        assert np.all(grids("rb_rate", basis, policy=4) == 0)
        assert np.all(grids("rb_vested", basis, policy=4) == rows[4]["Vested Reversionary Bonus"])


def test_interim_uses_opening_vested_bonus_and_switch(par_projection, par_case):
    report = par_case([par_policy(start="2024-07-31")])
    on = par_projection(report=report)
    off = par_projection(report=report, fields={"V_interim_bonus_on": 0})
    for basis, rate in ((layer, DEMO_RATES[f"rate_{layer}"]) for layer in BASES):
        assert on("policy_month")[1] == 18
        assert on("interim_bonus", basis)[1] == pytest.approx(rate * 1_450_000 * 5 / 12)
        assert np.all(off("interim_bonus", basis) == 0)


def test_death_sum_assured_floors(par_projection):
    rows = [
        par_policy("SEVEN", **{"Sum Assured": 100_000.0}),
        par_policy("SA"),
    ]
    grid = par_projection(rows)
    assert grid("sa_on_death", policy=0)[1] == 700_000
    assert grid("sa_on_death", policy=0)[73] == 735_000
    assert grid("sa_on_death", policy=1)[1] == 1_000_000


def test_derived_bonus_mode_changes_only_best_estimate(par_projection, par_case, par_run, tmp_path):
    declared = par_projection(report=par_case())
    original = pl.read_csv(par_run.parent / "basis/par_bonus_rates.csv")
    mode_one = original.with_columns(
        pl.when(pl.col("field") == "bonus_mode").then(1.0).otherwise(pl.col("value")).alias("value")
    )
    rates = tmp_path / "rates.csv"
    mode_one.write_csv(rates)
    with pytest.raises(
        AvkError, match="par_bonus_rates: rate_be_derived is required when bonus_mode is 1"
    ):
        par_case(input_paths={"par_bonus_rates": rates})
    derived_rates = original.filter(pl.col("field") == "rate_be").with_columns(
        pl.lit("rate_be_derived").alias("field"), pl.lit(0.05).alias("value")
    )
    pl.concat([mode_one, derived_rates]).write_csv(rates)
    derived = par_projection(report=par_case(input_paths={"par_bonus_rates": rates}))
    assert declared("rb_rate_basis", "be")[1] == DEMO_RATES["rate_be"]
    assert derived("rb_rate_basis", "be")[1] == 0.05
    for name in (
        "rb_rate_basis",
        "rb_rate",
        "rb_open",
        "rb_vesting",
        "rb_vested",
        "interim_bonus",
        "terminal_bonus",
        "death_benefit",
        "maturity_benefit",
        "guaranteed_benefit",
        "rb_closed_form",
    ):
        for basis in ("reserving", "mc"):
            np.testing.assert_array_equal(derived.get(name, basis), declared.get(name, basis))

    pl.concat([mode_one, derived_rates.with_columns(pl.lit(1.0).alias("value"))]).write_csv(rates)
    with pytest.raises(AvkError, match="par_bonus_rates: rate_be_derived must be below 1"):
        par_case(input_paths={"par_bonus_rates": rates})
