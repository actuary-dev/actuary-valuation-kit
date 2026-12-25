"""Why a result changed: the words and signs come from the engine's formulas, the figures from
the runs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import anyio
import polars as pl
import pytest
from avk import api

from avk_agents.assistant import cards, reasons
from avk_agents.assistant.reasons import Reading
from avk_agents.assistant.specs import Context, ReasonArgs
from avk_agents.assistant.tools import Toolbox

from .conftest import BASE, WORSE, FakeStudio, Json, Talk, of, said

SAVED = Path(__file__).parents[3] / "tests/saved/demo/10000/IMMEDIATE_ANNUITY/cases"
ANNUITY = "IMMEDIATE_ANNUITY"
DEATHS, CLAIMS = "DECREMENTS_DEATHS_BE", "CASHFLOWS_BE_DEATH_BENEFITS_BE"


def flows(monkeypatch: pytest.MonkeyPatch, studio: FakeStudio, held: dict[str, Json]) -> None:
    """Gives the runs these columns by month: the month before the first counts in no sum."""
    whole = studio.get

    async def get(path: str, /, **params: Any) -> Any:
        if not path.endswith("/series") or isinstance(params["columns"], str):
            return await whole(path, **params)
        columns = held.get(path.split("/")[-2], {})
        steps = {"Projection_Step": [0, 1, 2, 3]}
        return steps | {key: columns[key] for key in params["columns"] if key in columns}

    monkeypatch.setattr(studio, "get", get)


def test_why_after_a_change(
    talk: Talk, studio: FakeStudio, monkeypatch: pytest.MonkeyPatch
) -> None:
    flows(monkeypatch, studio, {
        BASE: {CLAIMS: [9.0, 9.0, 4_000.0, 6_000.0], DEATHS: [9.0, 9.0, 1.0, 2.0]},
        WORSE: {CLAIMS: [9.0, 9.0, 5_000.0, 7_500.0], DEATHS: [9.0, 9.0, 1.5, 2.5]},
    })  # fmt: skip
    talk.say("Compare the last two runs")
    events = talk.say("why?")
    told = said(events)
    assert "liability (income positive) fell by INR 200,000" in told
    assert (
        "Death benefits (the sum assured on each death) went up from INR 10,000 to INR 12,500"
        in told
    )
    assert "which lowers it; deaths went up from 3 to 4" in told or "from 3.00 to 4.00" in told
    (card,) = of(events, "card")
    assert card["data"]["rows"][0] | {"change_pct": 0} == {
        "label": "Death benefits", "a": 10_000.0, "b": 12_500.0, "change": 2_500.0,
        "change_pct": 0, "way": "lowers it",
    }  # fmt: skip
    assert studio.started == []


def test_no_reason_is_made_up(
    talk: Talk, studio: FakeStudio, monkeypatch: pytest.MonkeyPatch
) -> None:
    flows(monkeypatch, studio, {BASE: {CLAIMS: [1.0] * 4}, WORSE: {CLAIMS: [1.0] * 4}})
    talk.say("Compare the last two runs")
    assert "I cannot say why" in said(talk.say("why?"))
    monkeypatch.setattr(reasons, "expressions", lambda code: {})
    assert "AVK has no description" in said(talk.say("why?"))


@pytest.mark.parametrize(
    ("code", "source", "raises", "lowers"),
    [
        ("TERM", "bel", "premiums@be", "death_benefits@be"),
        ("TERM", "pvfp", "premiums@be", "death_benefits@be"),
        ("CREDIT_LIFE", "bel", "premiums@be", "death_benefits@be"),
        (ANNUITY, "reserve@be", "payments@be", "interest_on_cashflows@be"),
    ],
)
def test_signs_are_the_formulas(code: str, source: str, raises: str, lowers: str) -> None:
    found = Reading(code).parts(source).flows
    assert found[raises] == 1 and found[lowers] == -1


@pytest.mark.parametrize(
    ("case", "words"),
    [
        ("mortality decrease", ("rose by", "payments (", "went up from", "which raises it")),
        (
            "interest down",
            (
                "rose by",
                "the same in both, apart from the interest",
                "interest rates that discount",
            ),
        ),
    ],
)
def test_an_annuity_from_the_approved_tables(
    studio: FakeStudio, tmp_path: Path, case: str, words: tuple[str, ...]
) -> None:
    """Fewer deaths raise the reserve of an annuity, which they lower for a term policy."""
    tables = {
        name: pl.read_parquet(path).rename(api.column_name)
        for name, path in (
            ("Base", SAVED / f"{ANNUITY}_Base_aggregate_output.parquet"),
            (case, SAVED / case / f"{ANNUITY}_{case}_aggregate_output.parquet"),
        )
    }
    measures = [name for name in cards.measures(ANNUITY) if "RESERVE_" in name]
    run = studio.held[WORSE]
    run["run"] |= {"products": [ANNUITY], "run_type": "Sensitivities"}
    run["run_file"] = {"Cases": [{"Name": case}]}
    run["headline"] = [
        {"file": name, "product": ANNUITY, "case": name, "step": 1,
         "values": table.filter(pl.col("Projection_Step") == 1).select(
             [m for m in measures if m in table.columns]).to_dicts()[0]}
        for name, table in tables.items()
    ]  # fmt: skip
    whole = studio.get

    async def get(path: str, /, **params: Any) -> Any:
        if path.endswith("/series"):
            table = tables[params["path"]]
            return {key: table[key].to_list() for key in params["columns"] if key in table.columns}
        return await whole(path, **params)

    studio.get = get  # type: ignore[method-assign]
    tools = Toolbox(studio, tmp_path)
    context = Context(run_id=WORSE, product=ANNUITY)
    result = anyio.run(tools.explain_reason, ReasonArgs(), context)
    print(result.say)
    assert all(word in result.say for word in words)


def test_the_change_that_is_named_is_the_one_explained(
    talk: Talk, studio: FakeStudio, monkeypatch: pytest.MonkeyPatch
) -> None:
    meta = studio._add(
        "20260103-100000-cccc", "Two", ["Deaths up 10pct", "Lapses up 10pct"], scale=1
    )
    flows(monkeypatch, studio, {})
    tools = Toolbox(studio, studio.home)
    for change, words in (("deaths", "Deaths up 10%: "), ("lapses", "Lapses up 10%: ")):
        found = anyio.run(
            tools.explain_reason, ReasonArgs(change=change), Context(run_id=meta["id"])
        )
        assert found.say.startswith(words)
    with pytest.raises(cards.NotFound, match='did not change .*It tried "Deaths up 10%"'):
        anyio.run(tools.explain_reason, ReasonArgs(change="expenses"), Context(run_id=meta["id"]))


def test_values_by_policy_say_when_they_do_not_add_up(talk: Talk, studio: FakeStudio) -> None:
    assert "do not add up" not in said(talk.say("Which policies changed most?"))
    studio.policy_step = 0
    assert "do not add up" in said(talk.say("Which policies changed most?"))


def test_why_is_about_the_two_runs_that_were_just_shown(
    talk: Talk, studio: FakeStudio, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also when the last run holds a change of its own, and after another question of its kind."""
    studio._add("20260103-100000-cccc", "Lapses", ["Lapses up 10pct"], scale=1)
    flows(monkeypatch, studio, {})
    studio.held = {key: studio.held[key] for key in sorted(studio.held, reverse=True)}
    shown = said(talk.say("Compare the last two runs"))
    assert "rose by INR 109,091" in shown and "rose by INR 109,091" in said(talk.say("why?"))
    assert "Lapses" not in said(talk.say("why did profit rise?"))
    (card,) = of(talk.say("Which policies changed most?"), "card")
    assert [source["run_id"] for source in card["sources"]] == [WORSE, "20260103-100000-cccc"]
    assert "INR 1,000,000 to INR 909,091" in said(talk.say("What moved?"))
    assert "INR 1,000,000 to INR 909,091" in said(talk.say("why?"))
