"""Every option a user can select has an entry that names its case, and every entry is real."""

import ast
from collections import Counter
from functools import cache
from pathlib import Path

import pytest

from .render import DOCUMENT, ROOT, document, entries
from .universe import ELSEWHERE, PRODUCTS, Item, every_product, universe

EVIDENCE = {"independent calculator", "same as a proven value", "refused", "open"}
# Boundary states come from the product rules, not from a list in the code.
BY_HAND = "state"


def key(row: dict[str, object]) -> Item:
    return str(row["product"]), str(row["dimension"]), str(row["value"])


def missing(items: frozenset[Item], rows: list[dict[str, object]]) -> list[Item]:
    return sorted(items - {key(row) for row in rows})


@cache
def functions(path: str) -> frozenset[str]:
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    return frozenset(node.name for node in tree.body if isinstance(node, ast.FunctionDef))


@pytest.mark.parametrize("product", PRODUCTS)
def test_every_option_has_an_entry(product):
    absent = missing(universe(product), entries())
    assert not absent, (
        f"No reference case is named for {absent}. Prove it with the independent calculator, "
        "then add it to tests/reference_cases/coverage.json."
    )


def test_a_new_option_is_reported():
    new = ("UNIVERSAL_LIFE", "Death Benefit Option", "Return of premium")
    assert missing(universe("UNIVERSAL_LIFE") | {new}, entries()) == [new]


@pytest.mark.parametrize("product", PRODUCTS)
def test_no_entry_outlives_its_option(product):
    named = {key(row) for row in entries() if row["product"] == product}
    named = {item for item in named if item[1] != BY_HAND}
    assert named <= universe(product), sorted(named - universe(product))


def test_entries_are_complete_and_name_real_tests():
    rows = entries()
    assert not [item for item, count in Counter(map(key, rows)).items() if count > 1]
    for row in rows:
        assert row["evidence"] in EVIDENCE and str(row["what"]).endswith("."), key(row)
        assert bool(row["tests"]) != (row["evidence"] == "open"), key(row)
        assert ("note" in row) == (row["evidence"] == "open"), key(row)
        for test in row["tests"]:
            path, name = test.split("::")
            assert name in functions(path), f"{key(row)}: there is no test {test}"


def test_every_product_is_accounted_for():
    """A new product needs entries here, or a place where its tests are."""
    assert set(every_product()) <= set(PRODUCTS) | set(ELSEWHERE)
    assert not set(PRODUCTS) & set(ELSEWHERE)


def test_the_calculators_share_no_code_with_the_engine():
    for name in (
        "savings/oracle",
        "savings/deferred_oracle",
        "immediate_annuity/oracle",
        "credit_life/oracle",
    ):
        assert "avk" not in imports(Path("tests") / f"{name}.py")
    assert "avk" not in imports(Path("tests/universal_life/oracle.py"))


def imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse((ROOT / path).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add((node.module or "").split(".")[0])
    return found


def test_the_document_is_current():
    text = DOCUMENT.read_text(encoding="utf-8")
    assert text == document(text, entries()), "Run python tests/reference_cases/render.py"
