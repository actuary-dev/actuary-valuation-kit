"""VM-22 hand cases, input gate and reproducibility on invented annuities."""

import json
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest
from numba import get_num_threads, set_num_threads

from avk.api import ConfigError, InputError, check, resolve_scope, run
from avk.demo.generate import generate
from avk.products.us_annuity.bindings import FIXED, INCOME
from avk.runs.estimates import workload
from avk.runs.readiness import run_kernels
from avk.runs.us_annuity_reserves import allocate, present_values

BLOCK = "US_Annuity_Reserves"


def demo(folder: Path, code: str = FIXED) -> Path:
    generate(folder, code, 40, 209)
    return folder / "reserves.json"


def change(file: Path, **settings: Any) -> None:
    cfg = json.loads(file.read_text())
    cfg[BLOCK] = {key: value for key, value in (cfg[BLOCK] | settings).items() if value is not None}
    file.write_text(json.dumps(cfg))


def test_year_ends():
    start = np.zeros((1, 24))
    end = np.zeros_like(start)
    start[0, [0, 12]] = [10, 6]
    end[0, [0, 11, 23]] = [8, 12, -40]
    growth = np.ones_like(start)
    growth[0, [0, 11, 23]] = 2
    # 10 + 8/2 + 12/4, then 6/4 - 40/8.
    np.testing.assert_array_equal(present_values(start, end, growth), [[0, 17, 13.5]])


def test_shortfall_only_lowers_income():
    amounts = allocate(
        120,
        np.array([130.0, 10.0, 30.0]),
        np.array([100.0, 10.0, 30.0]),
        np.array([False, True, True]),
    )
    np.testing.assert_array_equal(amounts, [100, 5, 15])


def test_no_positive_weights():
    mav = np.array([30.0, 70.0])
    np.testing.assert_array_equal(allocate(120, mav, mav, np.array([False, True])), [36, 84])


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"Principle_Based_From": None}, "Only your company"),
        ({"Principle_Based_From": "2025-12-31"}, "Principle_Based_From"),
        ({"Principle_Based_From": "2029-01-02"}, "Principle_Based_From"),
        ({"Exclusion_Limit": None}, "Exclusion_Limit"),
        (
            {
                "Exclusion_Test": False,
                "Single_Scenario_Products": [INCOME],
                "Exclusion_Limit": None,
            },
            "Exclusion_Limit",
        ),
        ({"Improvement_Change": None}, "Improvement_Change"),
        ({"Exclusion_Limit": 0.0601}, "Exclusion_Limit"),
        ({"Improvement_Change": 0.0099}, "Improvement_Change"),
        ({"Improvement_Change": 1.0}, "Improvement_Change"),
        ({"Exclusion_Scenario_File": None}, "Exclusion_Scenario_File"),
        ({"Exclusion_Scenario_File": "invented_scenarios.csv"}, "16 scenarios"),
        ({"Single_Scenario_Products": [FIXED]}, "Single_Scenario_Products"),
        ({"Interest_Maintenance_Reserve": {"OTHER": 1}}, "OTHER"),
    ],
)
def test_settings(tmp_path: Path, settings: dict[str, Any], message: str):
    file = demo(tmp_path, INCOME)
    change(file, **settings)
    with pytest.raises((InputError, ConfigError), match=message):
        check(file)


@pytest.mark.parametrize(
    ("setting", "value", "message"),
    [
        ("Valuation_Date", "2025-12-31", "2026"),
        ("Projection_Term", 1, "Projection_Term"),
        ("Cases", [], "Cases"),
        (BLOCK, None, BLOCK),
    ],
)
def test_run_settings(tmp_path: Path, setting: str, value: Any, message: str):
    file = demo(tmp_path)
    file.write_text(json.dumps(json.loads(file.read_text()) | {setting: value}))
    with pytest.raises((InputError, ConfigError), match=message):
        check(file)


def test_short_scenario(tmp_path: Path):
    file = demo(tmp_path)
    paths = tmp_path / "invented_scenarios.csv"
    pl.read_csv(paths).slice(0, 10).write_csv(paths)
    with pytest.raises(InputError, match="each month"):
        check(file)


@pytest.mark.parametrize("code", [FIXED, INCOME])
def test_issued_from_2029(tmp_path: Path, code: str):
    file = demo(tmp_path, code)
    policies = tmp_path / "policies.csv"
    pl.read_csv(policies).head(1).with_columns(
        pl.lit("2029-01-01").alias("Policy Start Date")
    ).write_csv(policies)
    for path in (file, tmp_path / "valuation.json"):
        path.write_text(json.dumps(json.loads(path.read_text()) | {"Valuation_Date": "2029-12-31"}))
    with pytest.raises(InputError, match="VM-22"):
        check(tmp_path / "valuation.json")
    change(file, Principle_Based_From=None, Exclusion_Test=False)
    run(file)
    policy = pl.read_csv(tmp_path / "output" / "reserves" / f"{code}_reserve_by_policy.csv")
    assert policy["Rule"].to_list() == ["STOCHASTIC_RESERVE"]


@pytest.mark.parametrize("code", [FIXED, INCOME])
def test_approved_run(tmp_path: Path, code: str):
    file = demo(tmp_path, code)
    scope = resolve_scope(file)
    cfg = json.loads(file.read_text())
    file.write_text(json.dumps(cfg | {"Scope_Digest": scope.digest}))
    result = run(file, expected_scope=scope.digest)
    assert "standard projection" in result.notes[0]
    for name in ("invented_exclusion.csv", "invented_scenarios.csv"):
        path = tmp_path / name
        original = path.read_bytes()
        path.write_bytes(original.replace(b"0.042", b"0.043", 1))
        assert resolve_scope(file).digest != scope.digest
        path.write_bytes(original)


def test_threads_and_batches(tmp_path: Path):
    file = demo(tmp_path)
    change(file, Exclusion_Limit=0.001)
    cfg = json.loads(file.read_text())
    original = get_num_threads()
    try:
        results = []
        for threads, batch in [(1, 8), (4, 8), (4, 4096)]:
            set_num_threads(threads)
            file.write_text(json.dumps(cfg | {"Batch_Size": batch}))
            result = run(file, output=tmp_path / f"result-{threads}-{batch}")
            results.append({path.name: path.read_bytes() for path in result.files})
        assert "us_scenario_reserves.csv" in results[0]
        assert results[0] == results[1] == results[2]
    finally:
        set_num_threads(original)


def test_exclusion_precedes_single_scenario(tmp_path: Path):
    file = demo(tmp_path, INCOME)
    change(file, Single_Scenario_Products=[INCOME], Scenario_File=None)
    paths = tmp_path / "invented_exclusion.csv"
    data = pl.read_csv(paths)
    data.with_columns(pl.lit(0.04).alias(col) for col in data.columns[-2:]).write_csv(paths)
    run(file)
    rows = pl.read_csv(tmp_path / "output/reserves/us_reserves.csv")
    assert "SINGLE_SCENARIO_RATIO" not in rows["Item"]
    assert (
        "passed the exclusion test" in rows.filter(pl.col("Item") == "FORMULA_RESERVE")["Note"][0]
    )


def test_missing_stochastic(tmp_path: Path):
    file = demo(tmp_path)
    change(file, Scenario_File=None, Exclusion_Test=False)
    result = run(file)
    assert "Add Scenario_File" in result.notes[1]
    assert not any("by_policy" in path.name for path in result.files)


def test_deterministic(tmp_path: Path):
    file = demo(tmp_path, INCOME)
    change(file, Exclusion_Test=False, Single_Scenario_Products=[INCOME], Improvement_Change=None)
    paths = tmp_path / "invented_exclusion.csv"
    data = pl.read_csv(paths)
    data.with_columns(pl.lit(0.04).alias(col) for col in data.columns[-2:]).write_csv(paths)
    held = {}
    for spread in (None, 0.005, 0.02):
        change(file, Alternative_Spread=spread)
        result = run(file)
        assert "deterministic" in result.notes[1]
        output = tmp_path / "output/reserves"
        assert pl.read_csv(output / "us_scenario_reserves.csv")["Scenario"].to_list() == [12]
        rows = pl.read_csv(output / "us_reserves.csv")
        held[spread] = rows.filter(pl.col("Item") == "DETERMINISTIC_RESERVE").row(0)
    # A mix that earns less needs more assets. One that earns more changes nothing.
    assert held[0.005][2] > held[None][2] == held[0.02][2]
    assert "Alternative_Spread of 0.005" in held[0.005][3]


def test_a_contract_from_2029_can_pass_the_exclusion_test(tmp_path: Path):
    """Section 3.G does not depend on the year of issue."""
    file = demo(tmp_path, INCOME)
    file.write_text(json.dumps(json.loads(file.read_text()) | {"Valuation_Date": "2029-12-31"}))
    paths = tmp_path / "invented_exclusion.csv"
    data = pl.read_csv(paths)
    data.with_columns(pl.lit(0.04).alias(col) for col in data.columns[-2:]).write_csv(paths)
    policies = tmp_path / "policies.csv"
    pl.read_csv(policies).head(1).with_columns(
        pl.lit("2029-01-01").alias("Policy Start Date")
    ).write_csv(policies)
    run(file)
    policy = pl.read_csv(tmp_path / f"output/reserves/{INCOME}_reserve_by_policy.csv")
    assert policy["Rule"].to_list() == ["FORMULA_RESERVE"]


@pytest.mark.parametrize(
    ("year", "note"), [(2026, "manages the risks of both"), (2027, "Disclose")]
)
def test_aggregate(tmp_path: Path, year: int, note: str):
    fixed = demo(tmp_path / "fixed")
    file = demo(tmp_path / "income", INCOME)
    cfg = json.loads(file.read_text())
    inputs = cfg["Inputs"]["Replace"]
    other = json.loads(fixed.read_text())["Inputs"]["Replace"]
    for name, location in other.items():
        inputs.setdefault(name, location)
    parameters = Path(inputs["product_parameters"]["Path"])
    extra = pl.read_csv(other["product_parameters"]["Path"]).filter(pl.col("product") == FIXED)
    pl.concat([pl.read_csv(parameters), extra]).write_csv(parameters)
    cfg.update(Products_to_run=[INCOME, FIXED], Valuation_Date=f"{year}-12-31")
    file.write_text(json.dumps(cfg))
    change(file, Aggregate=True, Exclusion_Test=False)
    result = run(file)
    assert note in result.notes[1]
    output = file.parent / "output/reserves"
    rows = pl.read_csv(output / "us_reserves.csv")
    assert rows["Item"][0] == "NOT_COVERED"
    assert rows["Product"][-1] == f"{FIXED} + {INCOME}"
    policies = [pl.read_csv(output / f"{code}_reserve_by_policy.csv") for code in (FIXED, INCOME)]
    assert sum(table["Minimum_Reserve"].sum() for table in policies) == pytest.approx(
        rows["Amount"][-1], rel=1e-12
    )
    assert all(
        set(table["Rule"]) == {"FORMULA_RESERVE", "STOCHASTIC_RESERVE"} for table in policies
    )


@pytest.mark.parametrize("code", [FIXED, INCOME])
def test_the_listed_kernels_are_the_ones_the_run_uses(tmp_path: Path, code: str):
    file = demo(tmp_path, code)
    law, scenarios = run_kernels(file)
    assert law.identity != scenarios.identity
    result = run(file)
    assert dict(result.kernels) == {code: scenarios.identity}
    assert all(info.compiled for info in run_kernels(file))


def test_settings_and_workload(tmp_path: Path):
    file = demo(tmp_path)
    plain = check(tmp_path / "valuation.json").config
    assert BLOCK not in plain.model_dump(mode="json", by_alias=True)
    first = workload(check(file))
    change(file, Aggregate=True)
    assert workload(check(file)).options != first.options


def test_issue_date_inclusive(tmp_path: Path):
    file = demo(tmp_path)
    change(file, Principle_Based_From="2026-07-01", Exclusion_Test=False)
    path = tmp_path / "policies.csv"
    pl.read_csv(path).head(2).with_columns(
        pl.Series("Policy Start Date", ["2026-06-30", "2026-07-01"])
    ).write_csv(path)
    run(file)
    policies = pl.read_csv(tmp_path / "output" / "reserves" / f"{FIXED}_reserve_by_policy.csv")
    assert policies["Rule"].to_list() == ["FORMULA_RESERVE", "STOCHASTIC_RESERVE"]


def test_no_published_rate_for_vm22(tmp_path: Path):
    file = demo(tmp_path)
    rates = tmp_path / "basis/us_fixed_annuity_valuation_rates.csv"
    pl.read_csv(rates).filter(pl.col("year") < 2026).write_csv(rates)
    with pytest.raises(InputError, match="valuation rate"):
        check(file)
    change(file, Exclusion_Test=False)
    run(file)
    change(file, Principle_Based_From="2027-01-01")
    with pytest.raises(InputError, match="valuation rate"):
        check(file)
