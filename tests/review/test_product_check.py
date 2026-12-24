"""A pack with the product check of its run: bound to the formulas, honest about its reach."""

import argparse
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from avk.conformance import check_product
from avk.review import verify_review_pack, write_review_pack
from avk.review.commands import add_pack_arguments
from avk.review.finished import FinishedRun
from avk.review.pack import ReviewPack
from avk.runtime.errors import InputError

type Runs = tuple[Path, Path]
type Write = Callable[..., ReviewPack]


@pytest.fixture(scope="module")
def checked(runs: Runs) -> dict[str, Any]:
    """The product check of run B, made from the run file that run B used."""
    record = FinishedRun(runs[1]).record
    return check_product(record["run_file"], policies=5).as_dict()


@pytest.fixture
def write(runs: Runs, tmp_path: Path) -> Write:
    def make(record: Any, run: int = 1, name: str = "pack") -> ReviewPack:
        file = tmp_path / "check.json"
        file.write_text(json.dumps(record), encoding="utf-8")
        return write_review_pack(runs[run], tmp_path / name, product_check=file)

    return make


def rules(pack: ReviewPack) -> dict[str, str]:
    return {item.rule: item.severity for item in pack.findings if item.where == "product check"}


def test_a_check_of_the_same_run_file_adds_no_point_to_review(
    write: Write, checked: dict[str, Any], runs: Runs
) -> None:
    assert checked["ok"] and checked["scope"] == FinishedRun(runs[1]).record["scope_digest"]
    pack = write(checked)
    assert rules(pack) == {"no independent figures": "info"}
    assert json.loads((pack.folder / "product-check.json").read_text("utf-8")) == checked
    report = (pack.folder / "report.html").read_text("utf-8")
    assert "How the formulas behaved when checked" in report and "5 of 12" in report
    assert verify_review_pack(pack.folder).ok


def test_a_failed_check_is_a_blocker_and_names_no_policy(
    write: Write, checked: dict[str, Any], runs: Runs
) -> None:
    number = sorted(FinishedRun(runs[1]).identifiers)[0]
    failed = json.loads(json.dumps(checked))
    failed["findings"][0] |= {"outcome": "failed", "detail": f"at step 3, policy {number}"}
    failed["ok"] = False
    pack = write(failed)
    assert rules(pack)["product check failed"] == "blocker"
    assert any("this check failed" in decision.why for decision in pack.decisions)
    for name in ("product-check.json", "report.html", "findings.json"):
        assert number not in (pack.folder / name).read_text("utf-8")


@pytest.mark.parametrize("fault", ["says it failed", "says it passed", "leaves a check out"])
def test_a_check_that_contradicts_itself_is_refused(
    write: Write, checked: dict[str, Any], fault: str
) -> None:
    wrong = json.loads(json.dumps(checked))
    if fault == "says it failed":
        wrong["ok"] = False
    elif fault == "says it passed":
        wrong["findings"][0]["outcome"] = "failed"
    else:
        del wrong["findings"][1]
    with pytest.raises(InputError, match="contradicts itself or leaves out a check"):
        write(wrong)


def test_a_check_with_other_inputs_is_a_point_to_review(
    write: Write, checked: dict[str, Any]
) -> None:
    assert rules(write(checked, run=0))["product check on other inputs"] == "review"
    unknown = {name: value for name, value in checked.items() if name != "scope"}
    assert rules(write(unknown, name="older"))["product check on other inputs"] == "review"


def test_a_check_of_other_formulas_or_products_is_refused(
    write: Write, checked: dict[str, Any]
) -> None:
    other = json.loads(json.dumps(checked))
    other["products"][0]["kernel"] = "0" * 64
    with pytest.raises(InputError, match="used other formulas for Term"):
        write(other)
    renamed = json.loads(json.dumps(checked).replace('"TERM"', '"SAVINGS"'))
    with pytest.raises(InputError, match="covers Savings; the run values Term"):
        write(renamed)


@pytest.mark.parametrize(
    "change",
    [
        {"schema": "avk.conformance/9"},
        {"findings": []},
        {"products": []},
        {"findings": [{"product": "TERM"}]},
        {"products": "TERM"},
    ],
)
def test_a_file_that_is_no_whole_product_check_is_refused(
    write: Write, checked: dict[str, Any], change: dict[str, Any]
) -> None:
    with pytest.raises(InputError, match=r"check\.json"):
        write(checked | change)


def test_figures_that_were_compared_are_not_reported_as_missing(
    write: Write, checked: dict[str, Any]
) -> None:
    compared = json.loads(json.dumps(checked))
    for item in compared["findings"]:
        if item["outcome"] == "not checked":
            item |= {"outcome": "passed", "detail": "2 figures, each within its stated tolerance."}
    assert rules(write(compared)) == {}


def test_the_command_takes_the_file() -> None:
    parser = argparse.ArgumentParser()
    add_pack_arguments(parser.add_subparsers())
    args = parser.parse_args(["pack", "write", "run", "--out", "x", "--product-check", "c.json"])
    assert args.product_check == Path("c.json")
