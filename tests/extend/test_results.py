"""Connected tables keep the recorded figures and identify gaps."""

import json
from dataclasses import replace
from pathlib import Path

import polars as pl
import pytest

from avk.extend.create import new_package
from avk.extend.packages import on_trial, read_package
from avk.extend.results import comparison_table, totals
from avk.runtime.errors import InputError


@pytest.fixture
def output(tmp_path: Path) -> Path:
    record = {
        "status": "completed",
        "settings": {"Run_Type": "Valuation", "Products_to_run": ["TERM"]},
        "currency": "EUR",
    }
    (tmp_path / "run_record.json").write_text(json.dumps(record), encoding="utf-8")
    return tmp_path


def test_totals_keep_the_value_and_unit_once_across_formats(output: Path) -> None:
    reserve = "CASHFLOWS_NET_RESERVE_PP_RESERVING"
    lives = "DECREMENTS_LIVES_SO_END_BE"
    large = -1.2345678901234567e35
    frame = pl.DataFrame(
        {
            "Projection_Step": [1],
            reserve: [large],
            lives: [1e-12],
            "NONE": [None],
            "ZERO": [-0.0],
            "OTHER": [float("-inf")],
        }
    )
    frame.write_csv(output / "TERM_Base_aggregate_output.csv")
    frame.write_parquet(output / "TERM_Base_aggregate_output.parquet")
    rows, sections = totals(output, "example")
    assert [r["figures"] for r in rows] == [
        {reserve: large, lives: 1e-12, "NONE": None, "OTHER": "-inf"}
    ]
    table = "\n".join(sections)
    assert f"Net reserve per policy (reserving) | `{reserve}` | EUR | -123,456," in table
    assert f"`{lives}` | lives | 0.000000000001 |" in table
    assert "`NONE` | Not recorded | Missing |" in table
    assert "ZERO" not in table and "-inf" in table


def test_empty_missing_and_zero_are_distinct(output: Path) -> None:
    rows, sections = totals(output, "empty")
    assert not rows and "No aggregate tables" in sections[-1]
    path = output / "TERM_Base_aggregate_output.csv"
    path.write_text("Projection_Step,AMOUNT\n0,42\n", encoding="utf-8")
    rows, sections = totals(output, "missing")
    assert not rows and "No reporting row" in "\n".join(sections)
    path.write_text("Projection_Step,AMOUNT\n1,0\n", encoding="utf-8")
    rows, sections = totals(output, "zero")
    assert rows[0]["figures"] == {} and "No nonzero" in sections[-1]


def test_missing_or_altered_aggregate_is_not_reported(output: Path) -> None:
    path = output / "TERM_Base_aggregate_output.csv"
    record = output / "run_record.json"
    data = json.loads(record.read_text(encoding="utf-8"))
    data["outputs"] = {path.name: {"bytes": 0, "sha256": None}}
    record.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(InputError, match="missing"):
        totals(output, "missing")
    path.write_text("Projection_Step,AMOUNT\n1,12\n", encoding="utf-8")
    with pytest.raises(InputError, match="changed"):
        totals(output, "changed")


def test_repeated_scenario_is_not_counted_twice(output: Path) -> None:
    (output / "TERM_Base_aggregate_output.csv").write_text(
        "Scenario,Projection_Step,AMOUNT\n01,1,4\n01,1,8\n", encoding="utf-8"
    )
    with pytest.raises(InputError, match="repeated"):
        totals(output, "twice")


def test_run_uses_the_products_own_name(tmp_path: Path) -> None:
    folder = new_package(tmp_path, "extra-term", "TERM", name="Cover | A & B", policies=2)
    output = tmp_path / "output"
    output.mkdir()
    record = {"status": "completed", "settings": {"Products_to_run": ["EXTRA_TERM"]}}
    (output / "run_record.json").write_text(json.dumps(record), encoding="utf-8")
    (output / "EXTRA_TERM_Base_aggregate_output.csv").write_text(
        "Projection_Step,CASHFLOWS_NET_RESERVE_PP_RESERVING\n1,25\n", encoding="utf-8"
    )
    with on_trial(read_package(folder)):
        _, sections = totals(output, "example")
    assert r"Cover \| A &amp; B (`EXTRA_TERM`)" in "\n".join(sections)
    assert "currency not stated" in sections[-1]


def test_comparison_name_and_missing_report(package: Path) -> None:
    product = replace(read_package(package), name="A & B | *new*\n[link](x) <b> `test`")
    title, _, message = comparison_table(product)
    assert r"A &amp; B \| \*new\* \[link\](x) &lt;b&gt; \`test\`" in title
    assert "check_product" in message
    build = package / ".build"
    build.mkdir(exist_ok=True)
    report = {
        "digest": product.digest,
        "checks": [{"name": "What changed from TERM", "status": "passed"}],
    }
    (build / "report.json").write_text(json.dumps(report), encoding="utf-8")
    assert "No shared results changed" in comparison_table(product)[-1]


def test_invalid_comparison_does_not_silently_drop_changes(package: Path) -> None:
    product = read_package(package)
    build = package / ".build"
    build.mkdir(exist_ok=True)
    row = {"column": "AMOUNT", "sum_of_changes": -1}
    for changes in ([row, row], [{"column": "AMOUNT"}]):
        report = {"digest": product.digest, "changed": changes}
        (build / "report.json").write_text(json.dumps(report), encoding="utf-8")
        with pytest.raises(InputError, match="Check the product again"):
            comparison_table(product)
