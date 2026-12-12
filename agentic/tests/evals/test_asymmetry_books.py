"""The asymmetry books (plan section 14, dataset 3; mechanisms of plan 9.3): the stored dataset,
its labels, the run files each book becomes, the digest check (gap G12) and the mechanism scores,
all without the engine."""

from __future__ import annotations

import asyncio
import dataclasses
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from avk_agents.evals import datasets
from avk_agents.evals.asymmetry import (
    BookError,
    check_digests,
    guarantee_table,
    mechanism_scores,
    named_mechanisms,
    run_files,
)
from avk_agents.evals.datasets import AsymmetryBook, AsymmetryBooks, BookDigests
from avk_agents.evals.driver import world_session

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
SCORED = ("N1", "N2", "N3", "N4", "N5", "N7")


def _script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _book(name: str, must: tuple[str, ...], **fields: Any) -> AsymmetryBook:
    content: dict[str, Any] = {
        "name": name,
        "description": f"book {name}",
        "guarantee": "demo",
        "dynamic_lapse": "off",
        "must": must,
        "must_not": tuple(m for m in SCORED if m not in must),
        **fields,
    }
    return AsymmetryBook.model_validate(content)


def test_the_stored_dataset_labels_every_book_and_records_its_digests() -> None:
    books = datasets.asymmetry_books()
    assert books.product == "UNIT_LINKED" and books.policies == 200 <= 1000
    assert books.unscored == ("N6",) and len(books.books) == 6
    for book in books.books:
        assert sorted({*book.must, *book.must_not}) == sorted(SCORED)
        assert "N1" in book.must  # the zero floor (E8) is always on
        assert book.digests is not None
        # One generated book behind every lever setting: the same policy data file.
        assert book.digests.policies == books.books[0].digests.policies  # type: ignore[union-attr]
        levers = {"N3": book.guarantee != "off", "N4": book.dynamic_lapse != "off"}
        assert set(book.digests.variants) == {m for m, on in levers.items() if on}
    # N2 (stress capital) needs an official StressCapital run: one book carries it.
    assert [b.name for b in books.books if b.capital] == ["guarantee-demo"]
    assert [b.name for b in books.books if "N2" in b.must] == ["guarantee-demo"]
    # Dynamic lapse on the reserving and BE bases only leaves the MC BEL bit-identical.
    lapse = {b.name: "N4" in b.must for b in books.books if b.dynamic_lapse != "off"}
    assert lapse == {
        "dynamic-lapse": True,
        "dynamic-lapse-guarantee": True,
        "dynamic-lapse-reserving": False,
    }


def test_labels_must_partition_the_scored_mechanisms() -> None:
    with pytest.raises(ValidationError, match="both must and must not"):
        _book("both", ("N1",), must_not=("N1", "N2", "N3", "N4", "N5", "N7"))
    content = datasets.asymmetry_books().model_dump(mode="json")
    content["books"] = [_book("a", ("N1",)).model_dump(mode="json")]
    AsymmetryBooks.model_validate(content)
    content["books"][0]["must_not"] = ["N2", "N3"]  # N4, N5 and N7 left unlabelled
    with pytest.raises(ValidationError, match="label every scored mechanism"):
        AsymmetryBooks.model_validate(content)
    content["books"] = [_book("a", ("N1",)).model_dump(mode="json")] * 2
    with pytest.raises(ValidationError, match="unique"):
        AsymmetryBooks.model_validate(content)
    with pytest.raises(ValidationError):
        AsymmetryBooks.model_validate({**content, "policies": 1001})


def test_mechanism_scores_by_hand() -> None:
    """Recall over the must labels, precision over the labelled mechanisms named.

    a: must N1, N3; names N1, N2 and N6  -> recall 1 of 2; precision N1 yes, N2 no (N6 unscored)
    b: must N1;     names N1, N4         -> recall 1 of 1; precision N1 yes, N4 no
    c: must N1, N4; refused, names none  -> recall 0 of 2; nothing to score for precision
    Recall 2/5 = 40%; precision 2/4 = 50%.
    """
    results = [
        (_book("a", ("N1", "N3")), frozenset({"N1", "N2", "N6"}), "answered"),
        (_book("b", ("N1",)), frozenset({"N1", "N4"}), "answered"),
        (_book("c", ("N1", "N4")), frozenset(), "refused"),
    ]
    recall, precision = mechanism_scores(results)
    assert (recall.passed, recall.total) == (2, 5)
    assert (precision.passed, precision.total) == (2, 4)
    assert recall.failures == [
        "a: N3 not named (answered)",
        "c: N1 not named (refused)",
        "c: N4 not named (refused)",
    ]
    assert precision.failures == [
        "a: names N2, labelled must not",
        "b: names N4, labelled must not",
    ]


def test_the_guarantee_lever_leaves_pension_variants_alone() -> None:
    source = (
        "﻿key,field,value\n"
        "UL_A,pension_on,0\nUL_A,gmmb_on,1\nUL_A,guarantee_charge,0.004\nUL_A,fund_charge,0.01\n"
        "UL_P,pension_on,1\nUL_P,gmmb_on,1\nUL_P,guarantee_charge,0.002\n"
    ).encode()
    table = guarantee_table(source, {"gmmb_on": 0.0, "guarantee_charge": 0.0})
    assert table.decode("utf-8") == (
        "key,field,value\n"
        "UL_A,pension_on,0\nUL_A,gmmb_on,0.0\nUL_A,guarantee_charge,0.0\nUL_A,fund_charge,0.01\n"
        "UL_P,pension_on,1\nUL_P,gmmb_on,1\nUL_P,guarantee_charge,0.002\n"
    )


def _generated(folder: Path) -> None:
    source = folder / "book"
    (source / "inputs").mkdir(parents=True)
    (source / "inputs" / "ul_variants.csv").write_text(
        "key,field,value\nUL_A,pension_on,0\nUL_A,gmmb_on,0\n", encoding="utf-8"
    )
    valuation = {
        "Run_Type": "Valuation",
        "Output_path": "output",
        "Inputs": {"Replace": {"ul_variants": "inputs/ul_variants.csv"}},
    }
    (source / "valuation.json").write_text(json.dumps(valuation), encoding="utf-8")


def test_each_lever_that_is_on_gets_a_counterfactual_run_file(tmp_path: Path) -> None:
    _generated(tmp_path)
    both = _book("both", ("N1", "N3", "N4"), guarantee="all", dynamic_lapse="mc")
    files = run_files(tmp_path, both)
    assert set(files) == {"official", "N3", "N4"}
    content = {key: json.loads(path.read_bytes()) for key, path in files.items()}
    replaced = {key: c["Inputs"]["Replace"]["ul_variants"]["Path"] for key, c in content.items()}
    variants = {key: Path(path).name for key, path in replaced.items()}
    assert variants == {
        "official": "ul_variants_guarantee_all.csv",
        "N3": "ul_variants_guarantee_off.csv",  # only the guarantee switched off
        "N4": "ul_variants_guarantee_all.csv",
    }
    assert content["official"]["Dynamic_Lapse"]["mc"]["Enabled"] is True
    assert content["official"]["Dynamic_Lapse"]["reserving"]["Enabled"] is False
    assert content["N3"]["Dynamic_Lapse"] == content["official"]["Dynamic_Lapse"]
    assert "Dynamic_Lapse" not in content["N4"]  # only dynamic lapse switched off
    guaranteed = (tmp_path / "inputs" / "ul_variants_guarantee_all.csv").read_text("utf-8")
    assert "UL_A,gmmb_on,1.0" in guaranteed
    # A book with no lever on has its official run file only, on the generated inputs.
    plain = _book("plain", ("N1",), guarantee="off")
    plain_files = run_files(tmp_path, plain)
    assert set(plain_files) == {"official"}
    assert run_files(tmp_path, _book("demo", ("N1", "N3"))).keys() == {"official", "N3"}


def test_a_book_that_no_longer_matches_its_digests_is_refused() -> None:
    digests = BookDigests(policies="p" * 64, official="o" * 64, variants={"N3": "v" * 64})
    book = _book("a", ("N1", "N3"), digests=digests.model_dump())
    check_digests(book, digests)  # the stored book: accepted
    changed = digests.model_copy(update={"official": "x" * 64})
    with pytest.raises(BookError, match="G12"):
        check_digests(book, changed)
    with pytest.raises(BookError, match="--record"):
        check_digests(_book("b", ("N1",)), digests)


def test_recorded_digests_keep_the_dataset_readable(tmp_path: Path) -> None:
    record_digests = _script("build_asymmetry_books").record_digests
    content = datasets.asymmetry_books().model_dump(mode="json", exclude_none=True)
    for book in content["books"]:
        book.pop("digests", None)
    path = tmp_path / "books.yaml"
    path.write_text(
        "# header line one\n# header line two\n" + yaml.safe_dump(content, sort_keys=False), "utf-8"
    )
    found = {"policies": "a" * 64, "official": "b" * 64, "variants": {"N3": "c" * 64}}
    record_digests(path, {"guarantee-demo": found})
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# header line one\n# header line two\nproduct: UNIT_LINKED\n")
    assert "must: [N1, N2, N3]" in text  # labels stay in flow style
    books = datasets.asymmetry_books(path)
    recorded = {b.name: b.digests for b in books.books}
    assert recorded["guarantee-demo"] == BookDigests.model_validate(found)
    assert recorded["no-guarantee"] is None


@pytest.mark.integration
def test_the_world_q3_answer_names_its_mechanisms_from_its_findings() -> None:
    """The demo world's Q3 names the general-fund floor (N1) and the stress-capital floor (N2);
    the days-based floor parameter is ruled out and names nothing."""
    example = next(e for e in datasets.examples() if e.id == "q3-plan")

    async def ask() -> Any:
        async with world_session(example) as session:
            return await session.run(example)

    run = asyncio.run(ask())
    assert run.status == "answered"
    assert named_mechanisms(run) == frozenset({"N1", "N2"})
    refused = dataclasses.replace(run, state={**run.state, "draft": None})
    assert named_mechanisms(refused) == frozenset()
