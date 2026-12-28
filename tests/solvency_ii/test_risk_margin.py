"""The risk margin against hand calculations and the second calculation."""

from pathlib import Path

import numpy as np
import polars as pl
import pytest
import second_calculation as second
from test_best_estimate import amounts

from avk.api import ConfigError, run
from avk.runs.solvency_ii_risk_margin import read_capital, risk_margin, time_factors

SPOTS = np.array([0.02, 0.025, 0.03])


def test_three_years_by_hand() -> None:
    capital = np.array([1000.0, 600.0, 200.0])
    factors = [1 / 1.02, 1 / 1.025**2, 1 / 1.03**3]
    old = 0.06 * (1000 * factors[0] + 600 * factors[1] + 200 * factors[2])
    new = 0.0475 * (1000 * factors[0] + 0.96 * 600 * factors[1] + 0.96**2 * 200 * factors[2])
    assert risk_margin(capital, SPOTS, "before_2027") == pytest.approx(old, rel=1e-14)
    assert risk_margin(capital, SPOTS, "from_2027") == pytest.approx(new, rel=1e-14)


def test_the_time_factor_stops_at_one_half_in_year_17() -> None:
    factors = time_factors(40, "from_2027")
    assert factors[16] == pytest.approx(0.96**16)
    assert factors[16] > 0.5
    assert factors[17:].tolist() == [0.5] * 23
    assert time_factors(40, "before_2027").tolist() == [1.0] * 40


@pytest.mark.parametrize("version", ["before_2027", "from_2027"])
def test_a_supplied_run_off_of_capital(run_file, curve, tmp_path, version):
    capital = [90000 * 0.93**year for year in range(60)]
    file = tmp_path / "capital.csv"
    lines = ["year,capital", *(f"{year},{amount!r}" for year, amount in enumerate(capital))]
    file.write_text("\n".join(lines), encoding="utf-8")
    config = run_file(
        "CREDIT_LIFE", f"margin-{version}", Rule_Version=version, Risk_Margin_Capital=str(file)
    )
    run(config)
    folder = config.parent / f"margin-{version}"
    actual = amounts(folder)
    expected = second.risk_margin(capital, pl.read_csv(curve)["rate"].to_list(), version)
    assert actual["All", "risk_margin"] == pytest.approx(expected, rel=1e-12)
    provisions = actual["All", "gross_best_estimate"] + expected
    assert actual["All", "technical_provisions"] == pytest.approx(provisions, rel=1e-12)
    assert actual["All", "net_technical_provisions"] == pytest.approx(
        provisions - actual["All", "reinsurance_recoverables"], rel=1e-12
    )
    years = pl.read_csv(folder / "solvency_ii_risk_margin.csv")
    assert years["COST_OF_CAPITAL"].sum() == pytest.approx(expected, rel=1e-12)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("capital\n5", "columns year and capital"),
        ("year,capital\n", "a row for year 0"),
        ("year,capital\n1,5", "without a gap"),
        ("year,capital\n0,5,6", "without a gap"),
        ("year,capital\n0,many", "expected a finite number"),
        ("year,capital\n0,-1", "must not be negative"),
        ("year,capital\n0,1\n1,1\n2,1", "3 years and the curve has 2"),
    ],
)
def test_a_wrong_capital_file_says_what_to_change(tmp_path: Path, text: str, message: str) -> None:
    file = tmp_path / "capital.csv"
    file.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        read_capital(file, 2)
