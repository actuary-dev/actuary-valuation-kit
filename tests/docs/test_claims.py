"""What the README and the comparison page say AVK does, and what shows it.

A claim that is reworded fails here until its proof is looked at again. Counts and product lists are
read from the engine."""

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from avk.api import capability_manifest

ROOT = Path(__file__).resolve().parents[2]
WORDS = "zero one two three four five six seven eight nine ten eleven twelve".split()
PRODUCTS = {  # as the README names them
    "Term": "TERM",
    "accidental death": "ACCIDENTAL_DEATH_RIDER",
    "critical illness": "CRITICAL_ILLNESS_RIDER",
    "disability": "DISABILITY_RIDER",
    "credit life": "CREDIT_LIFE",
    "Participating endowment": "PARTICIPATING",
    "Unit-linked": "UNIT_LINKED",
    "Savings endowment": "NONPAR_SAVINGS",
    "immediate annuity": "IMMEDIATE_ANNUITY",
    "deferred annuity": "DEFERRED_ANNUITY",
    "universal life": "UNIVERSAL_LIFE",
    "United States level term": "US_TERM",
    "United States whole life": "US_WHOLE_LIFE",
    "US universal life with no-lapse guarantee": "US_UNIVERSAL_LIFE",
    "United States fixed annuity": "US_FIXED_ANNUITY",
    "United States income annuity": "US_INCOME_ANNUITY",
}
PROOFS = [
    (page, *claim.values())
    for page, claims in yaml.safe_load(
        (Path(__file__).with_name("claims.yml")).read_text("utf-8")
    ).items()
    for claim in claims
]


def raw(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def words(path: str) -> str:
    """The page as one line, without its marks for bold text and links."""
    return re.sub(r"\s+", " ", re.sub(r"\]\([^)]*\)|[*\[]", "", raw(path)))


def products() -> dict[str, Any]:
    manifest = capability_manifest()
    return {product["code"]: product for product in manifest["products"]}


@pytest.mark.parametrize(("page", "claim", "proof", "text"), PROOFS, ids=[p[1] for p in PROOFS])
def test_a_claim_is_still_made_and_still_shown(
    page: str, claim: str, proof: str, text: str
) -> None:
    assert claim in words(page), f"{page} no longer says this: look at its proof again"
    assert text in raw(proof), f"{proof} no longer shows it"


def test_the_table_of_products_is_what_the_engine_offers() -> None:
    table = re.findall(r"^\| (.+?) \| (Valuation.*?) \|$", raw("README.md"), re.M)
    codes = {name.lower(): code for name, code in PRODUCTS.items()}
    offered, seen = products(), set()
    for names, runs in table:
        # "immediate and deferred annuity" names two products
        for name in names.lower().replace("immediate and", "immediate annuity,").split(", "):
            product = offered[codes[name.strip()]]
            seen.add(product["code"])
            can = {mode for mode, detail in product["modes"].items() if detail["supported"]}
            said = {"Valuation"}
            said |= {"Cases"} if "cases" in runs else set()
            said |= {"StressCapital"} if "stress capital" in runs else set()
            said |= {"IFRS17", "IFRS17 roll-forward"} if "IFRS 17" in runs else set()
            if "statutory reserves" in runs:
                said.add("USReserves")
            if product["code"] == "US_UNIVERSAL_LIFE":
                assert (
                    "universal life with a no-lapse guarantee: net premium, deterministic, "
                    "stochastic and minimum reserve under VM-20, without policy loans and "
                    "withdrawals"
                ) in runs
                said.add("USReserves")
            if "reserve before VM-22 and under VM-22, without the standard projection" in runs:
                said.add("USAnnuityReserves")
            # The table leaves Solvency II out: every product but those of the United States has it.
            assert said == can - {"TechnicalProvisions", "SolvencyII"}, name
            if "IFRS 17" in runs:
                assert ("variable fee" in runs) == ("VFA" in str(product["measurement_model"])), (
                    name
                )
    assert seen == set(offered)
    models = re.search(r"^\| Models included \| ([^|]+)", raw("docs/comparison.md"), re.M)
    assert models is not None
    assert models[1].strip() == (
        "Term, three riders, credit life, unit-linked, participating, savings, "
        "two annuities, universal life, United States level term and whole life, "
        "US universal life with no-lapse guarantee, "
        "United States fixed and income annuities (reserve before VM-22 and under VM-22, "
        "without the standard projection)"
    ), "compare the list with the products of the engine"
    assert len(offered) == 16


def test_counts_are_the_counts() -> None:
    report = words("docs/validation-report.md")
    cells = re.search(r"AVK offers (\d+) combinations .*? covers (\d+) of them", report)
    assert cells is not None
    assert f"covers {cells[2]} of the {cells[1]} combinations" in words("README.md")
    tasks = raw("docs/good-first-issues.md")
    without, code = (
        len(re.findall(r"^### ", part, re.M)) for part in tasks.split("## With a little")
    )
    total = WORDS[without + code]
    assert f"{total} small tasks" in words("README.md")
    opening = f"{total.capitalize()} small tasks. {WORDS[without].capitalize()} need no code"
    assert opening in words("docs/good-first-issues.md")
    assert f"lists {total}, {WORDS[without]} of them without code" in words("CONTRIBUTING.md")
    examples = len(list((ROOT / "docs/tutorials/extending/extensions").iterdir()))
    for page in ("docs/index.md", "docs/describe-a-product.md", "docs/tutorials/extending.md"):
        assert re.search(
            rf"\b{WORDS[examples]} (finished examples|products made)", words(page), re.I
        ), page


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="needs the Git repository")
def test_the_download_stays_as_small_as_the_page_says() -> None:
    command = ["git", "archive", "--format=zip", "HEAD"]
    archive = subprocess.run(command, cwd=ROOT, capture_output=True, check=True).stdout
    said = re.search(
        r"download of AVK itself, which is under (\d+) MB", words("docs/getting-started.md")
    )
    assert said is not None and len(archive) < int(said[1]) * 1_000_000
