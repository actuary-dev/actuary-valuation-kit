"""The registered skeleton product: compile, check, run, the demo book and its records."""

import json
from datetime import date

import numpy as np
import polars as pl
import pytest

from avk.cli import main
from avk.demo.generate import PRODUCTS, generate
from avk.demo.participating import PARAMETERS, TABLES
from avk.demo.participating_book import ARCHETYPES, INVALID_RULES
from avk.inputs.par_scenario_paths import TABLE as SCENARIO_PATHS
from avk.products.participating import bindings, formulas
from avk.products.participating.preparation import PREPARED_FIELDS
from avk.products.participating.validation import (
    ParticipatingPolicyValidator,
    check_policies_against_tables,
    whole_months,
)
from avk.products.registry import ProductRegistry
from avk.runs.check import check
from avk.runtime.errors import AvkError
from avk.testing.parity import compare

from .conftest import load_tables

VALUATION = date(2025, 12, 31)


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    folder = tmp_path_factory.mktemp("par-demo")
    return generate(folder, "PARTICIPATING", 200, 209)


def test_formula_contract_matches_the_bindings():
    assert formulas.PARAMETERS == bindings.PARAMETERS
    assert formulas.MODES == tuple(bindings.MODES.values())
    assert formulas.Participating.FIELDS == PREPARED_FIELDS
    assert formulas.Participating.BASES == bindings.BASES
    assert formulas.Participating.LABEL == bindings.LABEL
    assert set(TABLES) == {*bindings.TABLES, SCENARIO_PATHS}


def test_registered_without_companions():
    factory = ProductRegistry.default().for_code("PARTICIPATING")
    assert factory.policy_table == "policies_par"
    assert factory.companion_tables == ()
    assert factory.measurement_model == "VFA"
    assert PRODUCTS == (
        "TERM",
        "ACCIDENTAL_DEATH_RIDER",
        "CRITICAL_ILLNESS_RIDER",
        "DISABILITY_RIDER",
        "CREDIT_LIFE",
    )


def test_compile(capsys):
    assert main(["compile", "PARTICIPATING"]) == 0
    summary = capsys.readouterr().out
    assert "PARTICIPATING:" in summary
    assert "columns" in summary


def test_demo_passes_check(demo):
    report = check(demo)
    assert report.points is not None and report.points.frame.height == 200
    assert set(report.contexts) == {"reserving", "be", "mc"}
    assert {p.name for p in demo.parent.iterdir() if p.is_file()} == {
        "policies.csv",
        "invalid_policies.csv",
        "valuation.json",
    }
    config = json.loads(demo.read_text())
    for name in (*TABLES, "mortality", "interest_rates", "product_parameters"):
        assert name in config["Inputs"]["Replace"]


def expected_flags(book: pl.DataFrame, step: int) -> dict[str, float]:
    start = pl.col("Policy Start Date").str.to_date()
    frame = book.select(
        (whole_months(start, VALUATION) + step).alias("m"),
        (pl.col("Policy Term (Years)") * 12).alias("term"),
        (pl.col("Premium Payment Term (Years)") * 12).alias("ppt"),
        (12 // pl.col("Premium Frequency")).alias("gap"),
        (pl.col("Policy Status") != 1).alias("paying"),
    )
    m = pl.col("m")
    return frame.select(
        ((m > 0) & (m <= pl.col("term"))).sum().cast(pl.Float64).alias("time_in_projection"),
        ((m <= pl.col("ppt")) & ((m - 1) % pl.col("gap") == 0) & pl.col("paying"))
        .sum()
        .cast(pl.Float64)
        .alias("time_premium_due"),
        ((m % 12 == 0) & (m <= pl.col("term")) & pl.col("paying"))
        .sum()
        .cast(pl.Float64)
        .alias("time_bonus_vests"),
        (m == pl.col("term")).sum().cast(pl.Float64).alias("time_maturity"),
    ).row(0, named=True)


def test_run_reports_the_flags(demo):
    from avk.api import run

    run(demo)
    folder = demo.parent
    aggregate = pl.read_csv(folder / "output/valuation/PARTICIPATING_Base_aggregate_output.csv")
    book = pl.read_csv(folder / "policies.csv")
    for step in (0, 1, 2, 13):
        actual = aggregate.filter(pl.col("Projection_Step") == step).row(0, named=True)
        expected = expected_flags(book, step)
        if step == 0:
            expected |= {"time_premium_due": 0.0, "time_bonus_vests": 0.0}
        assert {k: actual[k] for k in expected} == expected, step
    assert expected_flags(book, 1)["time_premium_due"] > 0
    assert expected_flags(book, 1)["time_bonus_vests"] > 0
    seriatim = pl.read_csv(folder / "output/valuation/PARTICIPATING_Base_seriatim_output.csv")
    assert seriatim.height == 200
    opening = aggregate.filter(pl.col("Projection_Step") == 0)
    for name in ("time_in_projection", "time_premium_due"):
        assert seriatim[name].sum() == opening[name].item()


@pytest.mark.parametrize("run_type", ["StressCapital", "IFRS17"])
def test_other_run_types_rejected(tmp_path, run_type):
    term = generate(tmp_path / "term", "TERM", 24, 209)
    source = json.loads(
        (
            term.parent / ("capital.json" if run_type == "StressCapital" else "measurement.json")
        ).read_text()
    )
    config = json.loads(generate(tmp_path / "par", "PARTICIPATING", 24, 209).read_text())
    config["Run_Type"] = run_type
    for key in ("Stress_Set", "IFRS17"):
        if key in source:
            config[key] = source[key]
    if run_type == "IFRS17":
        for name in ("locked", "ifrs17_interest_rates"):
            config["Inputs"]["Replace"][name] = source["Inputs"]["Replace"][name]
    path = tmp_path / "other.json"
    path.write_text(json.dumps(config))
    with pytest.raises(AvkError, match="PARTICIPATING supports Valuation and Sensitivities"):
        check(path)


def test_same_seed_is_byte_identical(tmp_path):
    first = generate(tmp_path / "a", "PARTICIPATING", 60, 7).parent
    second = generate(tmp_path / "b", "PARTICIPATING", 60, 7).parent
    for name in ("policies.csv", "invalid_policies.csv"):
        assert (first / name).read_bytes() == (second / name).read_bytes()
    for name in TABLES:
        assert (first / "basis" / f"{name}.csv").read_bytes() == (
            second / "basis" / f"{name}.csv"
        ).read_bytes()
    other = generate(tmp_path / "c", "PARTICIPATING", 60, 8).parent
    assert (other / "policies.csv").read_bytes() != (first / "policies.csv").read_bytes()


def test_small_book_keeps_the_first_archetypes(tmp_path):
    book = pl.read_csv(generate(tmp_path, "PARTICIPATING", 5, 209).parent / "policies.csv")
    assert book.height == 5
    assert book["Policy Start Date"].to_list() == [a[2] for a in ARCHETYPES[:5]]


def test_demo_opening_asset_shares_have_plausible_bounds(demo):
    book = pl.read_csv(demo.parent / "policies.csv").with_columns(
        whole_months(pl.col("Policy Start Date").str.to_date(), VALUATION).alias("duration")
    )
    duration = book["duration"].to_numpy()
    paid = book["Premiums Paid To Date"].to_numpy()
    share = book["Opening Asset Share"].to_numpy() / book["Asset Share Scaling"].to_numpy()
    # Accumulating every paid premium from issue without deductions bounds the
    # invented history, which credits each instalment only after it is due.
    upper = paid * (1 + PARAMETERS["historic_fund_return"]) ** (duration / 12)
    assert np.all(share >= 0)
    assert np.all(share <= upper + 0.01)
    assert np.any(share[paid > 0] > 0)
    assert np.all(share[duration == 0] == 0)


def test_other_products_configs_name_no_participating_table(tmp_path):
    for product in (*PRODUCTS, "UNIT_LINKED"):
        config = json.loads(generate(tmp_path / product, product, 12, 209).read_text())
        assert not set(config["Inputs"]["Replace"]) & set(TABLES)


def test_every_invalid_record_fails_its_rule(demo):
    tables = load_tables(demo.parent / "basis")
    invalid = pl.read_csv(
        demo.parent / "invalid_policies.csv",
        schema_overrides={"Revival Date": pl.String},
        infer_schema_length=None,
    )
    assert invalid.height == len(INVALID_RULES)
    for index, rule in enumerate(INVALID_RULES):
        row = invalid.slice(index, 1)
        assert ParticipatingPolicyValidator().validate_at(row, VALUATION) == []
        messages = check_policies_against_tables(row, tables, VALUATION)
        number = row["Policy Number"].item()
        assert any(rule in m for m in messages), (rule, messages)
        assert all(m.endswith(f"(1 policy(ies): {number})") for m in messages)
        # The source workbook's failing shape breaks entry and maturity age; others one rule.
        assert len(messages) == (2 if number.startswith("AGE") else 1), messages


def test_invalid_record_rejected_by_check(demo, tmp_path):
    config = json.loads(demo.read_text())
    config["Inputs"]["Replace"]["policies_par"] = {
        "Path": str(demo.parent / "invalid_policies.csv")
    }
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps(config))
    with pytest.raises(AvkError) as info:
        check(path)
    assert "policies_par: Age at Policy Start must lie within the variant's entry ages" in str(
        info.value
    )
    assert "AGE0000001" in str(info.value)


def test_streamed_book_matches_csv(demo, tmp_path):
    config = json.loads(demo.read_text())
    pl.read_csv(demo.parent / "policies.csv").write_parquet(tmp_path / "policies.parquet")
    config["Batch_Size"] = 7
    config["Inputs"]["Replace"]["policies_par"] = {
        "Source": "parquet",
        "Path": str(tmp_path / "policies.parquet"),
    }
    path = tmp_path / "streamed.json"
    path.write_text(json.dumps(config))
    whole = check(demo).points
    parts = check(path).points
    assert whole is not None and parts is not None
    whole.frame.select("Policy_Number", *PREPARED_FIELDS).write_csv(tmp_path / "whole.csv")
    parts.frame.select("Policy_Number", *PREPARED_FIELDS).write_csv(tmp_path / "parts.csv")
    classes = dict.fromkeys(("Policy_Number", *PREPARED_FIELDS), "identifier")
    compare(tmp_path / "parts.csv", tmp_path / "whole.csv", classes=classes).assert_ok()
