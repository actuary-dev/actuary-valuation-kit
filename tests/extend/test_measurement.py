"""IFRS 17 for a product made from term: the same measurement, over the product's own formulas."""

import json
import shutil
from pathlib import Path

import polars as pl
import pytest

from avk import api
from avk.extend.create import new_package

EXAMPLES = Path(__file__).parents[2] / "docs" / "tutorials" / "extending" / "extensions"


@pytest.fixture
def book(tmp_path) -> Path:
    api.generate_demo(tmp_path / "book", product="TERM", count=6)
    return tmp_path / "book"


def tables(book, run_file, code, **changes):
    """Every table of one run of the book, with the product's code taken out."""
    settings = json.loads((book / run_file).read_text(encoding="utf-8"))
    output = book / f"{code}-{run_file}-output"
    settings.update(Products_to_run=[code], Output_path=str(output), Output_seriatim_cf_flag=1)
    settings.update(changes)
    path = book / f"{code}-{run_file}"
    path.write_text(json.dumps(settings), encoding="utf-8")
    api.run(path)
    return {
        file.name.replace(code, "X"): pl.read_csv(file, infer_schema=False).with_columns(
            pl.all().str.replace_all(code, "X", literal=True)
        )
        for file in sorted(output.rglob("*.csv"))
    }


def test_an_unchanged_package_is_measured_as_term_is(book, tmp_path, trial):
    trial(new_package(tmp_path, "same", "TERM", policies=2))
    mine, term = (tables(book, "measurement.json", code) for code in ("SAME", "TERM"))
    assert mine and mine.keys() == term.keys()
    for name, table in term.items():
        assert mine[name].equals(table), name


def test_a_changed_product_is_measured_on_its_own_formulas(book, tmp_path, trial):
    folder = tmp_path / "extensions" / "decreasing-term"
    shutil.copytree(EXAMPLES / "decreasing-term", folder, ignore=shutil.ignore_patterns(".build"))
    trial(folder)
    mine, term = (tables(book, "measurement.json", code) for code in ("DECREASING_TERM", "TERM"))
    valued = tables(book, "valuation.json", "DECREASING_TERM")
    assert mine.keys() == term.keys()

    def claims(run):
        table = run["X_Base_aggregate_output.csv"]
        return table["CASHFLOWS_BE_DEATH_BENEFITS_BE"].cast(pl.Float64)

    def liability(run):
        return float(run["cases_impact.csv"]["BEL_CURRENT"][0])

    # The product's own falling claims are measured, and discounting can only shrink the saving.
    assert claims(mine).equals(claims(valued)[: len(claims(mine))])
    saving = (claims(term) - claims(mine)).sum()
    assert (claims(mine) <= claims(term)).all() and saving > 0
    assert 0 < liability(term) - liability(mine) < saving


def test_without_illness_the_cover_is_term_and_illness_adds_to_the_liability(book, tmp_path, trial):
    folder = tmp_path / "extensions" / "critical-illness-term"
    source = EXAMPLES / "critical-illness-term"
    shutil.copytree(source, folder, ignore=shutil.ignore_patterns(".build"))
    trial(folder)
    none = [{"Name": "no illness", "Shocks": {"morbidity": {"Multiplicative": 0}}}]
    mine, term = (
        tables(book, "measurement.json", code, Cases=none)
        for code in ("CRITICAL_ILLNESS_TERM", "TERM")
    )
    compared = 0
    for name, table in term.items():
        if "no illness" in name:
            assert mine[name].select(table.columns).equals(table), name
            compared += 1
    assert compared

    def liability(run):
        impact = run["cases_impact.csv"]
        return dict(zip(impact["Case"], impact["BEL_CURRENT"].cast(pl.Float64), strict=True))

    ill, usual = liability(mine), liability(term)
    assert ill["no illness"] == usual["no illness"] == usual["Base"] < ill["Base"]
