"""The chat on a United States book: a valuation, and a run of the statutory reserves."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from avk import api
from fastapi.testclient import TestClient

from avk_agents.agents.offline.intake import classify
from avk_agents.assistant import cards, reserves
from avk_agents.assistant.language import understand
from avk_agents.assistant.site import create_site
from avk_agents.plugs.keys import FileKeys
from avk_agents.plugs.store import Plugs

from .conftest import TERM, FakeStudio, Json, Talk, of, said
from .test_site import console

VALUATION, RESERVES = "20260301-100000-aaaa", "20260302-100000-bbbb"
NET, GROSS = reserves.WRITTEN["NET_PREMIUM_RESERVE"], "CASHFLOWS_GROSS_PREMIUM_VALUE_RESERVING"
US_TERM: Json = TERM | {
    "code": "US_TERM",
    "label": "United States level term",
    "headline_metrics": [GROSS, "CASHFLOWS_GROSS_PREMIUM_VALUE_BE"],
    "headline_step": 0,
}
TABLE = """Product,Item,Amount,Note
US_TERM,NET_PREMIUM_RESERVE,5000000.0,Sum over the policies in force
US_TERM,DEFERRED_PREMIUM,400000.0,Net premiums still to fall due in the policy year
US_TERM,DETERMINISTIC_RESERVE,6100000.0,Scenario 12
US_TERM,EXCLUSION_RATIO,0.0412,Passed: below 0.06
US_TERM,MINIMUM_RESERVE,6500000.0,The deterministic reserve decides
US_TERM,NOT_COVERED,,Reinsurance is not covered
"""


@pytest.fixture
def american(studio: FakeStudio, monkeypatch: pytest.MonkeyPatch) -> FakeStudio:
    """One book of US_TERM, valued and then run for its statutory reserves."""
    studio.held.clear()
    for run_id, label, run_type in (
        (VALUATION, "Level term", "Valuation"),
        (RESERVES, "Statutory reserves", "USReserves"),
    ):
        run = studio._add(run_id, label, [], scale=1.0)
        run |= {"run_type": run_type, "products": ["US_TERM"], "currency": "USD"}
        studio.held[run_id]["headline"] = [
            {
                "file": "US_TERM_Base_aggregate_output.csv",
                "product": "US_TERM",
                "case": "Base",
                "step": 0,
                "values": {GROSS: 2_000_000.0, "CASHFLOWS_GROSS_PREMIUM_VALUE_BE": -900_000.0},
            }
        ]
    asked, download = studio.get, studio.download

    async def get(path: str, /, **params: Any) -> Any:
        found = await asked(path, **params)
        amounts = {NET: 5_000_000.0, GROSS: 2_000_000.0}
        return found | {"amount": amounts[params["measure"]]} if path.endswith("/trace") else found

    async def products() -> dict[str, Json]:
        return {"TERM": TERM, "US_TERM": US_TERM}

    async def hand_out(run_id: str, path: str, target: Path) -> Path:
        if path != reserves.FILE:
            return await download(run_id, path, target)
        target.write_text(TABLE, encoding="utf-8")
        return target

    monkeypatch.setattr(studio, "get", get)
    monkeypatch.setattr(studio, "products", products)
    monkeypatch.setattr(studio, "download", hand_out)
    return studio


def test_a_us_term_run_gives_its_figures_with_their_meaning(
    talk: Talk, american: FakeStudio
) -> None:
    # A valuation: the reserve that was asked for, not the gross premium value beside it.
    answer = talk.say("How is the net premium reserve calculated?", run_id=VALUATION)
    assert "Net premium reserve (reserving) is USD 5,000,000." in said(answer)
    assert "lives in force at the end of the month" in said(answer)
    assert "lives in force" in said(talk.say("What is the net premium reserve?", run_id=VALUATION))
    # What a valuation does not hold is said, with the run that has it.
    told = said(talk.say("How is the minimum reserve calculated?", run_id=VALUATION))
    assert "A valuation has no minimum reserve" in told and "reserves.json" in told

    # us_reserves.csv: the whole table, then one amount.
    answer = talk.say("Show the results of this run", run_id=RESERVES)
    assert "Minimum reserve is USD 6,500,000. The deterministic reserve decides." in said(answer)
    assert "Exclusion ratio is 0.0412. Passed: below 0.06." in said(answer)
    assert "Reinsurance is not covered" in said(answer)
    table = of(answer, "card")[0]
    assert table["sources"][0]["table"] == reserves.FILE
    assert {"figure": "Deterministic reserve", "value": 6_100_000.0, "note": "Scenario 12"} in (
        table["data"]["rows"]
    )
    for words in ("What is the minimum reserve?", "How is the minimum reserve calculated?"):
        answer = talk.say(words, run_id=RESERVES)
        assert "Minimum reserve is USD 6,500,000." in said(answer), words
        assert reserves.MEANINGS["MINIMUM_RESERVE"] in said(answer), words
        assert of(answer, "card")[0]["data"]["value"] == 6_500_000.0, words
    told = said(talk.say("What is the stochastic reserve?", run_id=RESERVES))
    assert "This run has no stochastic reserve" in told and "Scenario_File" in told


@pytest.mark.parametrize(
    ("text", "product"),
    [
        ("Run my US term book", "US_TERM"),
        ("Value my United States term book", "US_TERM"),
        ("run the U.S. level term book", "US_TERM"),
        ("run my united states whole life book", "US_WHOLE_LIFE"),
        ("Run my term book", "TERM"),
    ],
)
def test_the_country_names_the_product(text: str, product: str) -> None:
    known = {code: TERM | {"code": code} for code in ("TERM", "US_TERM", "US_WHOLE_LIFE")}
    labels = {
        "TERM": "Term",
        "US_TERM": "United States level term",
        "US_WHOLE_LIFE": "United States whole life",
    }
    known = {code: info | {"label": labels[code]} for code, info in known.items()}
    assert understand(text, known) == ("propose_run", {"product": product})
    question = text.lower().replace("run", "why did the reserves change for").replace("value", "")
    assert classify(question).products == (product,)


def test_us_is_not_always_the_country() -> None:
    known = {code: TERM | {"code": code, "label": code} for code in ("TERM", "US_TERM")}
    asked = understand("show us term results", known)
    assert asked is None or asked[1].get("product") != "US_TERM"
    assert classify("show us term reserves by driver").products == ("TERM",)


def test_a_premium_is_not_the_value_of_the_premiums() -> None:
    known = cards.measures("US_TERM")
    with pytest.raises(cards.NotFound):
        cards.pick("premium", US_TERM["headline_metrics"], known)
    assert cards.pick("gross premium value", US_TERM["headline_metrics"], known).name == GROSS


@pytest.mark.engine
def test_a_us_book_on_the_real_engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    api.generate_demo(tmp_path / "book", "US_TERM", 40)
    plugs = Plugs(tmp_path, keys=FileKeys(tmp_path / "k.json"), environment={})
    site = create_site(tmp_path / "home", console(), access_key="k" * 40, plugs=plugs)
    with TestClient(site, base_url="http://127.0.0.1") as client:
        client.post("/api/access", json={"key": "k" * 40})
        client.get("/api/session")
        book = client.post("/api/workspaces", json={"folder": str(tmp_path / "book")}).json()

        def finished(path: str, key: str) -> Json:
            while True:
                seen: Json = client.get(path).json()
                seen = seen.get("run", seen)
                if seen[key] in ("ready", "completed", "failed"):
                    return seen
                time.sleep(0.2)

        def run(run_file: str) -> str:
            """Checked, approved and run, as the Studio does it."""
            setup = {"workspace": book["id"], "run_file": run_file, "label": run_file}
            scope = client.post("/api/scopes", json={"setup": setup}).json()
            scope = finished(f"/api/scopes/{scope['id']}", "state")
            assert scope["state"] == "ready", scope.get("error")
            body = {"digest": scope["digest"], "setup": setup}
            approved = client.post(f"/api/scopes/{scope['id']}/approve", json=body | {"by": "Test"})
            assert approved.status_code == 200, approved.text
            started = client.post("/api/runs", json=body | {"scope": scope["id"]}).json()["run"]
            done = finished(f"/api/runs/{started['id']}", "status")
            assert done["status"] == "completed", done["error"]
            return str(started["id"])

        def table(run_id: str, name: str) -> pl.DataFrame:
            held = client.get(f"/api/runs/{run_id}/download?path=output/{name}")
            (tmp_path / "held.csv").write_bytes(held.content)
            return pl.read_csv(tmp_path / "held.csv")

        talk, valuation = Talk(client), run("valuation.json")
        frame = table(valuation, "US_TERM_Base_aggregate_output.csv")
        opening = frame.filter(pl.col("Projection_Step") == 0)
        reserve = opening[reserves.WRITTEN["NET_PREMIUM_RESERVE"]][0]
        assert reserve > 0
        answer = talk.say("How is the net premium reserve calculated?", run_id=valuation)
        assert of(answer, "card")[0]["data"]["value"] == pytest.approx(reserve, rel=1e-12)
        assert "The net premium reserve of the lives in force" in said(answer)

        statutory = run("reserves.json")
        amounts = dict(table(statutory, reserves.FILE).select("Item", "Amount").rows())
        for item in ("MINIMUM_RESERVE", "DETERMINISTIC_RESERVE", "STOCHASTIC_RESERVE"):
            words = item.lower().replace("_", " ")
            answer = talk.say(f"What is the {words}?", run_id=statutory)
            assert of(answer, "card")[0]["data"]["value"] == amounts[item], item
            assert reserves.MEANINGS[item] in said(answer)
        told = said(talk.say("Show the results of this run", run_id=statutory))
        assert "Minimum reserve is" in told and "Exclusion ratio is" in told
