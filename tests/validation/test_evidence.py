"""The validation report shows the tests there are, and claims nothing else."""

import ast
from functools import cache

import pytest

from .evidence import CHECKS, DOCUMENT, EVIDENCE, ROOT, document, offered

# These record faults or guard the report itself. They prove no figure right.
NOT_EVIDENCE = {"test_known_faults.py", "test_evidence.py"}


@cache
def names_in(path: str) -> frozenset[str]:
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    return frozenset(
        n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
    )


@cache
def text_near(path: str) -> str:
    return "\n".join(
        p.read_text(encoding="utf-8")
        for p in (ROOT / path).parent.glob("*.py")
        if p.name != "evidence.py"
    )


def test_every_claim_names_a_real_test_and_an_offered_figure():
    cells = offered()
    for test, kind, runs, products, bases in EVIDENCE:
        path, name = test.split("::")
        assert name in names_in(path), test
        assert kind in CHECKS and kind != "saved", test
        for product in products:
            assert product in text_near(path), (test, product)
            for run in runs:
                there = {cell[2] for cell in cells if cell[:2] == (product, run)}
                assert there and set(bases) <= there, (test, product, run)


def test_every_validation_test_is_in_the_report():
    named = {entry[0] for entry in EVIDENCE}
    for path in (ROOT / "tests" / "validation").glob("test_*.py"):
        if path.name not in NOT_EVIDENCE:
            relative = path.relative_to(ROOT).as_posix()
            missing = {f"{relative}::{name}" for name in names_in(relative)} - named
            assert not missing, f"Add to tests/validation/evidence.py: {sorted(missing)}"


def test_account_calculators_are_listed():
    for code in ("US_FIXED_ANNUITY", "US_UNIVERSAL_LIFE"):
        assert any(
            kind == "calculator" and "USGAAP" in runs and code in products and "be" in bases
            for _, kind, runs, products, bases in EVIDENCE
        )


def test_the_page_is_up_to_date():
    if not DOCUMENT.exists():
        pytest.fail("docs/validation-report.md is missing")
    text = DOCUMENT.read_text(encoding="utf-8")
    assert document(text) == text, "Run: python tests/validation/evidence.py"
