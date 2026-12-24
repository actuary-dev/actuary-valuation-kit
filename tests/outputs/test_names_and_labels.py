"""Result columns are variables in capitals, people read their plain names, and amounts are in $."""

import json
import re
from collections import defaultdict
from pathlib import Path

import polars as pl
import pytest

from avk.api import output_dictionary
from avk.outputs.labels import (
    column_label,
    in_currency,
    product_label,
    readable,
    run_type_label,
)
from avk.outputs.names import ROW_LABELS, column_name, with_column_names
from avk.products.registry import ProductRegistry
from avk.runs.registry import RunTypeRegistry
from avk.testing.demo import column_class

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "outputs/label_cases.json").read_text(encoding="utf-8"))
SAVED = json.loads((ROOT / "saved/demo/MANIFEST.json").read_text())["files"]
CODES = ProductRegistry.default().codes()


@pytest.fixture(scope="module")
def dictionary() -> pl.DataFrame:
    return output_dictionary()


def test_the_shared_cases_hold_for_the_engine():
    """The two web apps check the same file, so all three give a variable the same name."""
    assert {name: column_label(name) for name in CASES["columns"]} == CASES["columns"]
    assert {name: readable(name) for name in CASES["words"]} == CASES["words"]


def test_every_value_column_is_in_capitals(dictionary):
    names = set(dictionary["Output"]) - ROW_LABELS
    assert len(names) > 500
    assert not [name for name in names if name != name.upper()]


def test_plain_names_hold_no_variable(dictionary):
    names = {
        *dictionary["Output"],
        *(name for entry in SAVED.values() for name in entry["classes"]),
    }
    labels = {name: column_label(name) for name in names}
    assert not {name: label for name, label in labels.items() if "_" in label or not label}
    # A section or basis that is only a code in the name is a word in the label, or is absent.
    codes = re.compile(r"\b(MCEV|cashflows?|decrements?|pp|csm|bel|reins)\b")
    assert not {name: label for name, label in labels.items() if codes.search(label)}
    # A word is never said twice in a row.
    assert not [label for label in labels.values() if re.search(r"\b(\w+) \1\b", label)]


def test_a_table_shows_each_plain_name_once(dictionary):
    """Two columns share a plain name only when both hold the same formula column."""
    for (product, table), rows in dictionary.group_by("Product", "Table"):
        found = defaultdict(set)
        for name, source, basis in rows.select("Output", "Source", "Basis").iter_rows():
            found[column_label(name)].add((source, basis))
        assert not {k: v for k, v in found.items() if len(v) > 1}, (product, table)
    for file, entry in SAVED.items():
        if file.endswith("_aggregate_output.parquet") and "/valuation/" in file:
            continue  # the dictionary covers these
        found = defaultdict(set)
        for name in entry["classes"]:
            found[column_label(name)].add(re.sub("reinsurance", "reins", name.lower()))
        repeated = {k: v for k, v in found.items() if len(v) > 1}
        assert all("reins" in name for names in repeated.values() for name in names), file


@pytest.mark.parametrize("code", CODES)
def test_products_have_plain_names(code):
    assert "_" not in product_label(code) and product_label(code)[0].isupper()


@pytest.mark.parametrize("run_type", RunTypeRegistry.default().names())
def test_run_types_have_plain_names(run_type):
    assert not re.search(r"[a-z][A-Z]|IFRS1", run_type_label(run_type))


def test_amounts_are_in_dollars_unless_the_run_states_a_currency(dictionary):
    units = set(dictionary["Units"])
    assert {"$", "$ a year"} <= units
    assert not [text for text in units if "currency" in text.lower() or "per life" in text.lower()]
    assert in_currency("$ a year", None) == "$ a year"
    assert in_currency("$ a year", "INR") == "INR a year"


def test_files_written_before_the_rule_read_under_the_current_names():
    old = pl.DataFrame({"Projection_Step": [1], "MCEV_bel_BE": [2.0], "cohort": ["2025"]})
    new = ["Projection_Step", "MCEV_BEL_BE", "cohort"]
    assert with_column_names(old).columns == new
    assert with_column_names(old.lazy()).collect_schema().names() == new
    assert with_column_names(with_column_names(old)).columns == new
    assert column_name("cashflows_net_reserve_pp_reserving") == "CASHFLOWS_NET_RESERVE_PP_RESERVING"


def test_capitals_do_not_change_a_tolerance():
    """A decrement keeps its tight tolerance however the file spells its name."""
    checked = 0
    for file, entry in SAVED.items():
        for name, expected in entry["classes"].items():
            if expected in ("decrement", "rate", "value"):
                assert column_class(name.upper(), pl.Float64()) == column_class(name, pl.Float64())
                assert column_class(name.upper(), pl.Float64()) == expected, (file, name)
                checked += 1
    assert checked > 1000


def test_a_ratio_keeps_the_capitals_of_an_acronym(dictionary: pl.DataFrame):
    """`IFRS 17 best estimate liability / ...`, not `iFRS 17 ...`."""
    text = dictionary.select(pl.col(pl.String)).unpivot()["value"].drop_nulls()
    assert not [value for value in text.unique() if re.search(r"\b[a-z][A-Z]{2,}", value)]
