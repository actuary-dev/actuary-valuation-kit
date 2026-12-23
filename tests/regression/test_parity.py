import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from avk.testing.parity import compare

BASE_PVFP = 21_309_663.46
CASE_PVFP = 21_310_108.49


@pytest.mark.parametrize(
    ("column", "case_pvfp", "expected_ok"),
    [
        ("MCEV_PVFP_BE_CHANGE_PCT", np.nextafter(CASE_PVFP, np.inf), True),
        ("MCEV_PVFP_BE_CHANGE_PCT", CASE_PVFP * (1 + 1e-9), False),
        ("ordinary_rate", np.nextafter(CASE_PVFP, np.inf), False),
    ],
    ids=["one-ulp", "one-part-per-billion", "ordinary-rate"],
)
def test_change_pct_parity(tmp_path, column, case_pvfp, expected_ok):
    golden = tmp_path / "golden.parquet"
    candidate = tmp_path / "candidate.parquet"
    golden_pct = (CASE_PVFP - BASE_PVFP) / BASE_PVFP * 100
    candidate_pct = (case_pvfp - BASE_PVFP) / BASE_PVFP * 100
    assert candidate_pct != golden_pct
    pl.DataFrame({column: [golden_pct]}).write_parquet(golden)
    pl.DataFrame({column: [candidate_pct]}).write_parquet(candidate)

    report = compare(candidate, golden, classes={column: "rate"})

    assert report.ok is expected_ok, report.to_markdown()


SAVED = Path(__file__).resolve().parents[1] / "saved/demo"
# Every coverage-unit column that a saved IFRS 17 table carries, whatever its prefix.
COVERAGE_UNIT_COLUMNS = sorted(
    {
        name
        for entry in json.loads((SAVED / "MANIFEST.json").read_text())["files"].values()
        for name in entry["classes"]
        if "coverage_units" in name.lower()
    }
)


def test_saved_tables_carry_prefixed_coverage_units():
    assert {"IFRS17_COVERAGE_UNITS", "IFRS17_PV_COVERAGE_UNITS"} <= {
        name.upper() for name in COVERAGE_UNIT_COLUMNS
    }


@pytest.mark.parametrize("column", COVERAGE_UNIT_COLUMNS)
def test_coverage_units_never_use_the_money_floor(tmp_path, column):
    """A 0.000009 movement against an all-zero reference is a real movement in a count."""
    golden, candidate = tmp_path / "golden.parquet", tmp_path / "candidate.parquet"
    pl.DataFrame({"Projection_Step": [1, 2], column: [0.0, 0.0]}).write_parquet(golden)
    pl.DataFrame({"Projection_Step": [1, 2], column: [0.0, 0.000009]}).write_parquet(candidate)

    report = compare(candidate, golden, classes={"Projection_Step": "identifier", column: "value"})

    assert not report.ok
    assert next(c for c in report.columns if c.name == column).mismatches == 1


@pytest.mark.parametrize(
    ("movement", "expected_ok"), [(0.000009, True), (0.00002, False)], ids=["floor", "above"]
)
@pytest.mark.parametrize("column", ["IFRS17_bel", "CASHFLOWS_BE_DEATH_BENEFITS_BE"])
def test_money_floor_still_applies(tmp_path, column, movement, expected_ok):
    golden, candidate = tmp_path / "golden.parquet", tmp_path / "candidate.parquet"
    pl.DataFrame({column: [0.0]}).write_parquet(golden)
    pl.DataFrame({column: [movement]}).write_parquet(candidate)

    assert compare(candidate, golden, classes={column: "value"}).ok is expected_ok


def _policy_table(path, numbers):
    path.write_text(
        "Policy_Number,Projection_Step,Product,bel\n"
        + "".join(f"{n},1,TERM,100.0\n" for n in numbers),
        encoding="utf-8",
    )


CLASSES = {"Policy_Number": "identifier", "Projection_Step": "identifier", "Product": "text"}


@pytest.mark.parametrize(
    ("candidate_ids", "expected_ok"),
    [(["001", "2"], False), (["1", "002"], False), (["1", "2"], True)],
    ids=["leading-zero", "second-policy", "same"],
)
def test_csv_policy_numbers_compare_as_written(tmp_path, candidate_ids, expected_ok):
    golden, candidate = tmp_path / "golden.csv", tmp_path / "candidate.csv"
    _policy_table(golden, ["1", "2"])
    _policy_table(candidate, candidate_ids)

    report = compare(candidate, golden, classes={**CLASSES, "bel": "value"})

    assert report.ok is expected_ok, report.to_markdown()


def test_csv_identifier_matches_typed_parquet_reference(tmp_path):
    """A writer's CSV still matches a saved Parquet table whose step is an integer."""
    golden, candidate = tmp_path / "golden.parquet", tmp_path / "candidate.csv"
    pl.DataFrame(
        {"Policy_Number": ["001"], "Projection_Step": [1], "Product": ["TERM"], "bel": [100.0]}
    ).write_parquet(golden)
    _policy_table(candidate, ["001"])
    assert compare(candidate, golden, classes={**CLASSES, "bel": "value"}).ok
    _policy_table(candidate, ["1"])
    assert not compare(candidate, golden, classes={**CLASSES, "bel": "value"}).ok


def test_typed_numeric_identifiers_compare_by_value(tmp_path):
    """A float grid and an integer reference hold the same codes; text spellings still differ."""
    golden, candidate = tmp_path / "golden.parquet", tmp_path / "candidate.parquet"
    classes = {"code": "identifier", "label": "text"}
    pl.DataFrame({"code": [0, 1, 2], "label": ["a", "b", "c"]}).write_parquet(golden)
    pl.DataFrame({"code": [0.0, 1.0, 2.0], "label": ["a", "b", "c"]}).write_parquet(candidate)
    assert compare(candidate, golden, classes=classes).ok
    pl.DataFrame({"code": [0.0, 1.0, 3.0], "label": ["a", "b", "c"]}).write_parquet(candidate)
    assert not compare(candidate, golden, classes=classes).ok
    pl.DataFrame({"code": ["0", "1", "2"], "label": ["a", "b", "c"]}).write_parquet(golden)
    pl.DataFrame({"code": ["00", "1", "2"], "label": ["a", "b", "c"]}).write_parquet(candidate)
    assert not compare(candidate, golden, classes=classes).ok
