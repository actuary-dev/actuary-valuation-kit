"""The chat reads a valuation of the United States annuities: the reserve of the valuation law, and
the value on the company's own assumptions."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from avk import api

from avk_agents.agents.offline.intake import classify
from avk_agents.assistant import cards, reserves
from avk_agents.assistant.language import understand

from .conftest import TERM, FakeStudio, Json, Talk, of, said

VALUATION = "20260301-100000-aaaa"
RESERVES = "20260302-100000-bbbb"
NOTICE = "Scope notice supplied by this result file."
FORMULA, OWN, MARGINS = (
    cards.FORMULA_RESERVE,
    cards.OWN_ASSUMPTION_VALUE,
    "CASHFLOWS_RESERVE_RESERVING",
)
AMOUNTS = {FORMULA: 9_000_000.0, OWN: 8_000_000.0, "CASHFLOWS_SURRENDER_VALUE_RESERVING": 7e6}


@pytest.fixture(params=cards.ANNUITY_PRODUCTS)
def annuity(
    request: pytest.FixtureRequest, studio: FakeStudio, monkeypatch: pytest.MonkeyPatch
) -> str:
    """One valued book of the product."""
    code: str = request.param
    studio.held.clear()
    run = studio._add(VALUATION, "Annuities", [], scale=1.0)
    run |= {"run_type": "Valuation", "products": [code], "currency": "USD"}
    studio.held[VALUATION]["headline"] = [
        {
            "file": f"{code}_Base_aggregate_output.csv",
            "product": code,
            "case": "Base",
            "step": 0,
            "values": {MARGINS: 8_500_000.0, OWN: AMOUNTS[OWN]},
        }
    ]
    product: Json = TERM | {"code": code, "headline_metrics": [MARGINS, OWN], "headline_step": 0}
    asked = studio.get

    async def get(path: str, /, **params: Any) -> Any:
        found = await asked(path, **params)
        return found | {"amount": AMOUNTS[params["measure"]]} if path.endswith("/trace") else found

    async def products() -> dict[str, Json]:
        return {"TERM": TERM, code: product}

    monkeypatch.setattr(studio, "get", get)
    monkeypatch.setattr(studio, "products", products)
    return code


@pytest.mark.parametrize(
    ("question", "column", "meaning"),
    [
        ("What is the reserve?", FORMULA, "statutory reserve under the valuation law"),
        ("What is the statutory reserve?", FORMULA, "statutory reserve under the valuation law"),
        ("What is the own-assumption value?", OWN, "on your own assumptions"),
        (
            "What is the surrender value?",
            "CASHFLOWS_SURRENDER_VALUE_RESERVING",
            "if they all gave up their contracts",
        ),
    ],
)
def test_a_figure_comes_with_its_meaning(
    annuity: str, talk: Talk, question: str, column: str, meaning: str
) -> None:
    answer = talk.say(question, run_id=VALUATION)
    assert of(answer, "card")[0]["data"]["value"] == AMOUNTS[column]
    assert meaning in said(answer)


@pytest.fixture
def vm22(annuity: str, studio: FakeStudio, monkeypatch: pytest.MonkeyPatch) -> str:
    run = studio._add(RESERVES, "Annuity reserves", [], scale=1.0)
    run |= {"run_type": reserves.ANNUITY_RUN_TYPE, "products": [annuity], "currency": "USD"}
    studio.held[RESERVES]["headline"] = []
    optional = (
        "STOCHASTIC_RESERVE,3500000,Many scenarios"
        if annuity == "US_FIXED_ANNUITY"
        else "DETERMINISTIC_RESERVE,3500000,Scenario 12"
    )
    ratio = (
        f"{annuity},SINGLE_SCENARIO_RATIO,0.04,Single scenario test\n"
        if (annuity == "US_INCOME_ANNUITY")
        else ""
    )
    download = studio.download

    async def hand_out(run_id: str, path: str, target: Path) -> Path:
        if path != reserves.FILE:
            return await download(run_id, path, target)
        assert run_id == RESERVES
        target.write_text(
            f"Product,Item,Amount,Note\n,NOT_COVERED,,{NOTICE}\n"
            f"{annuity},MINIMUM_RESERVE,8000000,Reserve for the group\n"
            f"{annuity},FORMULA_RESERVE,4500000,Older issues\n"
            f"{annuity},EXCLUSION_RATIO,0.07,Exclusion test\n"
            f"{ratio}{annuity},{optional}\n",
            encoding="utf-8",
        )
        return target

    monkeypatch.setattr(studio, "download", hand_out)
    return annuity


def test_vm22_reserves_come_from_the_result_file(vm22: str, talk: Talk) -> None:
    stochastic = vm22 == "US_FIXED_ANNUITY"
    items = {
        "reserve": ("MINIMUM_RESERVE", 8_000_000),
        "minimum reserve": ("MINIMUM_RESERVE", 8_000_000),
        "formula reserve": ("FORMULA_RESERVE", 4_500_000),
        "exclusion ratio": ("EXCLUSION_RATIO", 0.07),
        "single scenario ratio": ("SINGLE_SCENARIO_RATIO", None if stochastic else 0.04),
        "stochastic reserve": ("STOCHASTIC_RESERVE", 3_500_000 if stochastic else None),
        "deterministic reserve": ("DETERMINISTIC_RESERVE", None if stochastic else 3_500_000),
    }
    for words, (item, value) in items.items():
        answer = talk.say(f"What is the {words}?", run_id=RESERVES)
        assert reserves.ANNUITY_MEANINGS[item] in said(answer), words
        assert (NOTICE in said(answer)) == (item == reserves.MINIMUM), words
        shown = of(answer, "card")
        if value is None:
            assert not shown and "This run has no" in said(answer), words
        else:
            assert shown[0]["data"]["value"] == value, words
            assert shown[0]["sources"][0]["table"] == reserves.FILE, words
            assert shown[0]["unit"] == ("" if item in reserves.RATIOS else "USD"), words
    for ratio in ("exclusion ratio", "single-scenario ratio"):
        answer = talk.say(f"How is the {ratio} calculated?", run_id=RESERVES)
        item = ratio.replace("-", " ").replace(" ", "_").upper()
        assert reserves.ANNUITY_MEANINGS[item] in said(answer), ratio
    overview = talk.say("Show the results of this run", run_id=RESERVES)
    assert NOTICE in said(overview)
    assert "Minimum reserve is USD 8,000,000." in said(overview)
    assert len(of(overview, "card")) == 1


def test_one_amount_for_both_products_together() -> None:
    codes = ["US_FIXED_ANNUITY", "US_INCOME_ANNUITY"]
    run = {"run_type": reserves.ANNUITY_RUN_TYPE, "products": codes, "currency": "USD", "id": "r"}
    row = {
        "Product": " + ".join(codes),
        "Item": reserves.MINIMUM,
        "AMOUNT": 5e6,
        "NOTE": "Together",
    }
    names = " and ".join(map(api.product_label, codes))
    text, (shown,) = reserves.figure(reserves.MINIMUM, [row], run)
    assert text.startswith(f"Minimum reserve of {names} is USD 5,000,000. Together. ")
    assert names in shown["title"]


def test_missing_minimum_still_comes_with_the_run_notice(
    vm22: str, talk: Talk, studio: FakeStudio, monkeypatch: pytest.MonkeyPatch
) -> None:
    download = studio.download

    async def hand_out(run_id: str, path: str, target: Path) -> Path:
        await download(run_id, path, target)
        data = target.read_text(encoding="utf-8")
        target.write_text(data.replace("MINIMUM_RESERVE,8000000,", "MINIMUM_RESERVE,,"), "utf-8")
        return target

    monkeypatch.setattr(studio, "download", hand_out)
    answer = talk.say("What is the reserve?", run_id=RESERVES)
    assert NOTICE in said(answer)
    assert "Minimum reserve: there is none." in said(answer)
    assert not of(answer, "card")


def test_valuation_points_to_vm22_for_its_reserves(annuity: str, talk: Talk) -> None:
    for item in ("stochastic reserve", "deterministic reserve", "minimum reserve"):
        for question in (f"What is the {item}?", f"How is the {item} calculated?"):
            answer = talk.say(question, run_id=VALUATION)
            assert "USAnnuityReserves" in said(answer), question
            assert "reserves.json" in said(answer), question
            assert not of(answer, "card"), question


@pytest.mark.parametrize(
    ("words", "code"),
    [
        ("run my us fixed annuity book", "US_FIXED_ANNUITY"),
        ("run my myga book", "US_FIXED_ANNUITY"),
        ("run my american income annuity book", "US_INCOME_ANNUITY"),
        ("run my united states spia book", "US_INCOME_ANNUITY"),
    ],
)
def test_both_chats_know_the_names(words: str, code: str) -> None:
    known = {
        one: TERM | {"code": one, "label": one.replace("_", " ").capitalize()}
        for one in ("TERM", "IMMEDIATE_ANNUITY", *cards.ANNUITY_PRODUCTS)
    }
    assert understand(words, known) == ("propose_run", {"product": code})
    assert classify(words.replace("run", "why did the reserves change for")).products == (code,)


def test_an_annuity_without_a_country_keeps_its_meaning() -> None:
    words = "why did the reserves change for my immediate annuity book"
    assert classify(words).products == ("IMMEDIATE_ANNUITY",)
