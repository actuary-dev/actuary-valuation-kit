"""The change between two runs, split into steps that are each a real run."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from avk import api
from fastapi.testclient import TestClient

from avk_agents.assistant import steps
from avk_agents.assistant.providers import FileKeys, Providers
from avk_agents.assistant.site import create_site
from avk_agents.assistant.studio import Studio

from .conftest import BASE, PROFIT, WORSE, FakeStudio, Talk, of, said
from .test_site import console

PRODUCT, POLICIES = "UNIT_LINKED", "policies_ul"
AMOUNT = "Annualised Premium"
KEY = "k" * 40


def later(folder: Path, *, date: str | None = None, **changed: Any) -> Path:
    """A second run file beside a book's: two policies left, two joined, one has other data,
    lapses are lower and, when given, the date is another."""
    held = json.loads((folder / "valuation.json").read_text(encoding="utf-8"))
    places = held["Inputs"]["Replace"]

    def rewrite(name: str, change: Any) -> None:
        source = Path(places[name]["Path"])
        frame = api.read_input(folder / "valuation.json", name)
        target = folder / f"later_{name}.csv"
        change(frame).write_csv(target)
        places[name]["Path"] = str(target) if source.is_absolute() else target.name

    names = [name for name in places if name in (POLICIES, "policy_funds_ul")]
    key = "Policy Number"
    ids = api.read_input(folder / "valuation.json", POLICIES)[key].to_list()
    renamed = {ids[0]: "N1", ids[1]: "N2"}  # two left, and two like them joined

    def book(frame: pl.DataFrame) -> pl.DataFrame:
        frame = frame.with_columns(pl.col(key).replace(renamed))
        if date:
            frame = frame.with_columns(pl.lit(date).alias("Valuation Date"))
        if AMOUNT not in frame.columns:
            return frame
        more = pl.when(pl.col(key) == ids[2]).then(pl.col(AMOUNT) * 0.9).otherwise(pl.col(AMOUNT))
        return frame.with_columns(more.alias(AMOUNT))

    for name in names:
        rewrite(name, book)
    lapse = "lapse_rates_ul"
    rewrite(lapse, lambda frame: frame.with_columns(pl.col("value") * 0.9))
    held |= changed | ({"Valuation_Date": date} if date else {})
    path = folder / "later.json"
    path.write_text(json.dumps(held), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def book(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("book")
    api.generate_demo(folder, count=20, product=PRODUCT)
    return folder


def test_each_step_adds_one_change_to_the_one_before(book: Path, tmp_path: Path) -> None:
    path = later(book, date="2026-06-30", Projection_Term=20)
    found = steps.between(
        book / "valuation.json", path, PRODUCT, POLICIES, tmp_path, date_first=False
    )
    names = [case["Name"] for case in found.cases]
    assert names[:3] == ["New policies", "Policies that left", "Changed policy data"]
    assert names[3].startswith("New lapse") and names[4:] == ["Valuation date"]
    assert list(found.labels) == names
    assert found.labels["New policies"] == "New policies (2)"
    assert found.left == ["the projection term setting"]
    heights = []
    for case in found.cases[:3]:
        place = case["Overrides"]["Policy_Data"][POLICIES]["Path"]
        heights.append(pl.read_csv(place, infer_schema=False).height)
    assert heights == [22, 20, 20]
    last = found.cases[-1]["Overrides"]
    assert set(last) == {"Policy_Data", "Tables", "Valuation_Date"} and len(last["Tables"]) == 1
    first = steps.between(
        book / "valuation.json", path, PRODUCT, POLICIES, tmp_path / "date", date_first=True
    )
    moved = first.cases[0]["Overrides"]
    assert first.cases[0]["Name"] == "Valuation date" and moved["Valuation_Date"] == "2026-06-30"
    stamped = pl.read_csv(moved["Policy_Data"][POLICIES]["Path"], infer_schema=False)
    assert set(stamped["Valuation Date"]) == {"2026-06-30"}  # the file names the date of its step
    earlier = pl.read_csv(
        found.cases[0]["Overrides"]["Policy_Data"][POLICIES]["Path"], infer_schema=False
    )
    assert set(earlier["Valuation Date"]) == {"2025-12-31"}


def test_the_same_inputs_give_no_steps(book: Path, tmp_path: Path) -> None:
    path = book / "valuation.json"
    found = steps.between(path, path, PRODUCT, POLICIES, tmp_path, date_first=False)
    assert found.cases == [] and found.left == []


@pytest.mark.parametrize("cases", [True, False])
def test_steps_wait_for_approval_and_the_rest_is_shown(
    talk: Talk, studio: FakeStudio, monkeypatch: pytest.MonkeyPatch, cases: bool
) -> None:
    """In one run with cases, or, for a product valued without cases, in a run for each step."""
    studio.takes_cases = cases
    labels = {"New policies": "New policies (2)", "Valuation date": "Time"}
    found = steps.Steps(
        [{"Name": name, "Overrides": {}} for name in labels], labels, ["the scenario files"]
    )
    monkeypatch.setattr(steps, "between", lambda *_, **__: found)
    for run in studio.held.values():
        run["setup"] = {"workspace": "book", "run_file": "valuation.json"}
    events = talk.say("What moved?")
    (held,) = of(events, "proposal")
    assert studio.started == [] and of(events, "card")  # the policies are shown meanwhile
    events = talk.decide(held, "approve")
    assert not of(events, "error")
    (card,) = of(events, "card")
    start, end = card["data"]["start"]["value"], card["data"]["end"]["value"]
    bars = card["data"]["bars"]
    assert [bar["label"] for bar in bars] == ["New policies (2)", "Time", "Unexplained"]
    assert start + sum(bar["value"] for bar in bars) == pytest.approx(end)
    assert "is unexplained" in said(events) and "the scenario files" in said(events)
    assert start == studio.held[BASE]["headline"][0]["values"][PROFIT]
    assert end == studio.held[WORSE]["headline"][0]["values"][PROFIT]

    # The steps are not "the last run", and asking again needs no second run.
    events = talk.say("What moved?")
    assert not of(events, "proposal") and of(events, "card")[0]["data"]["bars"] == bars
    assert len(studio.started) == (1 if cases else 2)


@pytest.mark.engine
def test_a_real_walk_ends_at_the_later_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    providers = Providers(tmp_path, keys=FileKeys(tmp_path / "k.json"), environment={})
    site = create_site(tmp_path, console(), access_key=KEY, providers=providers)
    with TestClient(site, base_url="http://127.0.0.1") as client:
        client.post("/api/access", json={"key": KEY})
        talk = Talk(client)
        (held,) = of(talk.say("Make a demo book of 20 unit linked policies"), "proposal")
        talk.decide(held, "approve")
        (place,) = (tmp_path / "books").iterdir()
        later(place, date="2026-01-31")

        async def run(file: str) -> None:
            studio = Studio(site, tmp_path, KEY)
            (space,) = await studio.books()
            setup = {"workspace": space["id"], "run_file": file, "label": file}
            seen = await studio.check(setup)
            started = await studio.start(seen["id"], seen["digest"], setup)

            async def quiet(_: Any) -> None: ...

            assert (await studio.finish_run(started["id"], quiet))["status"] == "completed"

        assert client.portal is not None
        client.portal.call(run, "valuation.json")
        client.portal.call(run, "later.json")
        events = talk.say("What moved?")
        assert of(events, "proposal"), said(events)
        events = talk.decide(of(events, "proposal")[0], "approve")
        assert not of(events, "error"), of(events, "error")
        (card,) = of(events, "card")
        labels = [bar["label"] for bar in card["data"]["bars"]]
        assert labels[:2] == ["New policies (2)", "Policies that left (2)"]
        assert "New: lapse rates ul" in labels
        assert labels[-1].startswith("Time") and "Nothing is left unexplained" in said(events)
