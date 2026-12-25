"""The products of the guide still pass every check, with their two sets of figures."""

import shutil
from pathlib import Path

import pytest

from avk.extend.checks import check_package

EXAMPLES = Path(__file__).parents[2] / "docs" / "tutorials" / "extending" / "extensions"


def copy(slug, tmp_path):
    target = tmp_path / "extensions" / slug
    shutil.copytree(EXAMPLES / slug, target, ignore=shutil.ignore_patterns(".build"))
    return target


@pytest.mark.parametrize(
    "slug",
    [
        "critical-illness-term",
        "decreasing-term",
        "double-endowment",
        "endowment-additions",
        "family-income",
        "limited-pay-term",
        "term-return-of-premium",
        "unit-linked-bonus",
        "whole-life",
    ],
)
def test_an_example_is_proven(slug, tmp_path):
    report = check_package(copy(slug, tmp_path), compare=True)
    assert report.proven, report.text()


def test_a_forgotten_replacement_is_found_by_the_second_calculation(tmp_path):
    folder = copy("decreasing-term", tmp_path)
    path = folder / "src" / "avk_ext_decreasing_term" / "formulas.py"
    text = path.read_text(encoding="utf-8")
    start = text.index("    @override\n    def claim_expenses")
    end = text.index("    @override\n    def coverage_units")
    path.write_text(text[:start] + text[end:], encoding="utf-8")
    report = check_package(folder, compare=True)
    failed = [item for item in report.checks if item["status"] == "failed"]
    assert "CASHFLOWS_GROSS_RESERVE_PP_RESERVING differs" in " ".join(i["detail"] for i in failed)
    assert not report.proven
