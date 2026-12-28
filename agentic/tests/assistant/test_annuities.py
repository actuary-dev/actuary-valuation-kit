"""The chat reads a valuation of the United States annuities: the reserve of the valuation law, and
the value on the company's own assumptions."""

from __future__ import annotations

from typing import Any

import pytest

from avk_agents.agents.offline.intake import classify
from avk_agents.assistant import cards
from avk_agents.assistant.language import understand

from .conftest import TERM, FakeStudio, Json, Talk, of, said

VALUATION = "20260301-100000-aaaa"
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
