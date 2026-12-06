from dataclasses import replace

import numpy as np
import polars as pl
import pytest

from avk.api import InputError, par_calibrate

from .conftest import VALUATION, par_policy
from .oracle import monthly_rate, project
from .oracle_inputs import oracle_basis, oracle_options, oracle_policy, oracle_switches


def test_three_rates_hit_target_on_their_own_flat_paths(par_run, par_case, tmp_path):
    report = par_case()
    folder = par_run.parent / "basis"
    raw = pl.read_csv(par_run.parent / "core-book.csv").row(0, named=True)
    policy = oracle_policy(raw, VALUATION)
    basis = oracle_basis(folder, raw, VALUATION)
    switches = oracle_switches(folder, raw)
    options = oracle_options(report.scenarios, 0, fixed_stress_liabilities=(0.0,) * 10, **switches)
    annual = {
        "be": basis.expected_return,
        "reserving": basis.valuation_rate,
        "mc": dict(basis.spot_curve)[policy.term_years],
    }
    output = tmp_path / "rates.csv"
    solved = par_calibrate(report.config, bonus_rates_output=output)
    assert solved["policy_number"].to_list() == [raw["Policy Number"]] * 3
    assert set(solved["basis"]) == set(annual)
    for result in solved.iter_rows(named=True):
        layer, rate = result["basis"], result["rate"]
        flat = (0.0,) + (monthly_rate(annual[layer]),) * (len(options.fund_returns) - 1)
        trial = replace(options, fund_returns=flat)

        def oracle_ratio(declared_rate, trial=trial):
            return project(
                policy, basis, replace(trial, declared_rate_override=declared_rate)
            ).bonus["payout_ratio"]

        expected = {"payout_ratio": oracle_ratio(rate)}
        assert expected["payout_ratio"] == pytest.approx(options.payout_target, abs=1e-10, rel=0)
        assert expected["payout_ratio"] == pytest.approx(result["payout_ratio"], abs=1e-10, rel=0)
        ratios = [oracle_ratio(rate + change) for change in (-0.005, 0, 0.005)]
        assert np.all(np.diff(ratios) > 0)
        left, right = rate - 0.005, rate + 0.005
        for _ in range(25):
            middle = (left + right) / 2
            if oracle_ratio(middle) < options.payout_target:
                left = middle
            else:
                right = middle
        assert rate == pytest.approx((left + right) / 2, abs=1e-9, rel=0)

    updated = pl.read_csv(output)
    assert updated.filter(pl.col("field") == "rate_be_derived").height == 2
    mode_one = updated.with_columns(
        pl.when(pl.col("field") == "bonus_mode").then(1).otherwise(pl.col("value")).alias("value")
    )
    mode_one.write_csv(output)
    new_report = par_case(input_paths={"par_bonus_rates": output})
    be_rate = solved.filter(pl.col("basis") == "be")["rate"].item()
    assert new_report.points.frame["B_rate_be_derived"][0] == be_rate


def test_calibration_unbracketed_rate_has_exact_error(par_case):
    # Even at a zero bonus rate the unusually high contractual guarantee is over target.
    row = par_policy(**{"Sum Assured": 9_000_000.0})
    report = par_case([row])
    with pytest.raises(
        InputError, match=r"^CORE / be: payout target is not bracketed on \[0, 0\.2\]$"
    ):
        par_calibrate(report.config, policy="CORE")
