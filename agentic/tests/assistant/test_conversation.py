"""Conversations over HTTP: the events of the contract, approvals, and a scripted model."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from avk_agents.assistant.loop import Assistant
from avk_agents.assistant.prose import LEFT_OUT
from avk_agents.assistant.routes import router
from avk_agents.assistant.specs import SPECS, TOOLS
from avk_agents.assistant.tools import Toolbox
from avk_agents.plugs.keys import FileKeys
from avk_agents.plugs.store import Plugs
from avk_agents.plugs.talk import Call, ModelError, Record, Reply, Tool

from .conftest import BASE, WORSE, FakeStudio, Json, Talk, of, said

SECRET = "sk-invented-0123456789"


def proposal(events: list[tuple[str, Json]]) -> Json:
    (found,) = of(events, "proposal")
    return found


# The contract ---------------------------------------------------------------------------------


def test_status_offline(talk: Talk) -> None:
    assert talk.http.get("/api/assistant/status").json() == {
        "available": True,
        "mode": "offline",
        "provider": None,
        "builder": {"available": True, "reason": None},
    }


def test_a_key_goes_in_and_never_comes_back(talk: Talk, assistant: Assistant) -> None:
    url = "/api/assistant/providers/groq"
    chosen = talk.http.put(url, json={"model": "m", "api_key": SECRET})
    assert chosen.json()["provider"] == {
        "id": "groq", "label": "Groq", "model": "m", "local": False,
    }  # fmt: skip
    bad = talk.http.put(url, json={"model": "m", "api_key": SECRET, "extra": 1})
    refused = talk.http.put(
        "/api/assistant/providers/custom",
        json={"model": "m", "api_key": SECRET, "base_url": "http://example.com/v1"},
    )
    assert (bad.status_code, refused.status_code) == (422, 422)
    listed = talk.http.get("/api/assistant/status")
    for answer in (chosen, refused, listed):
        assert SECRET not in answer.text
    assert talk.http.delete(url).json()["mode"] == "offline"


def test_a_comparison_streams_and_replays(talk: Talk) -> None:
    events = talk.say("Compare the last two runs")
    assert [event for event, _ in events] == [
        "tool", "tool", "card", "text", "suggestions", "done",
    ]  # fmt: skip
    (card,) = of(events, "card")
    assert set(card) == {"kind", "title", "unit", "data", "sources"}
    assert (card["kind"], card["unit"]) == ("comparison", "INR")
    assert (card["data"]["a_label"], card["data"]["b_label"]) == ("Base", "More deaths")
    assert card["data"]["rows"][-1] == {
        "label": "Present value of future profits (best estimate)",
        "a": 800_000.0, "b": 640_000.0, "change": -160_000.0, "change_pct": -20.0,
    }  # fmt: skip
    assert [source["run_id"] for source in card["sources"]] == [BASE, WORSE]
    assert set(card["sources"][0]) == {"run_id", "table", "column", "step", "case"}
    assert "fell by INR 200,000 (20.0%)" in said(events)

    asked, answered = talk.replay()
    assert asked == {"role": "user", "text": "Compare the last two runs"}
    kept = [(item["event"], item["data"]) for item in answered["events"]]
    assert kept == [events[1], *events[2:]]  # a finished tool replaces the running one
    (thread,) = talk.http.get("/api/assistant/threads").json()
    assert set(thread) == {"thread_id", "title", "updated_at"}
    assert thread["title"] == "Compare the last two runs"


def test_nothing_runs_until_it_is_approved(talk: Talk, studio: FakeStudio) -> None:
    events = talk.say("Run term with 15% more deaths and 10% more lapses")
    held = proposal(events)
    assert set(held) == {
        "id", "kind", "title", "summary", "changes", "estimate", "confirm_label",
    }  # fmt: skip
    assert held["kind"] == "change"
    assert held["estimate"] == {"seconds": 5.5, "policies": 200}
    assert held["changes"][0] == {
        "label": "Deaths, multiplied by",
        "path": "changes.0.multiply_by",
        "before": 1,
        "after": 1.15,
    }
    assert studio.started == []

    events = talk.decide(held, "approve")
    (setup,) = studio.started
    names = [case["Name"] for case in setup["settings"]["Cases"]]
    assert names == ["Deaths up 15pct", "Plus lapses up 10pct"]
    assert setup["settings"]["Cases"][1]["Shocks"] == {
        "mortality": {"Multiplicative": 1.15},
        "lapse": {"Multiplicative": 1.1},
    }
    (run,) = of(events, "run")
    assert set(run) == {"run_id", "title", "status", "stage", "progress"}
    kinds = [card["kind"] for card in of(events, "card")]
    assert kinds == ["comparison", "waterfall"]
    walk = of(events, "card")[1]["data"]
    assert [bar["label"] for bar in walk["bars"]] == ["Deaths up 15%", "Lapses up 10%"]
    total = walk["start"]["value"] + sum(bar["value"] for bar in walk["bars"])
    assert total == pytest.approx(walk["end"]["value"])

    again = talk.http.post(f"/api/assistant/proposals/{held['id']}", json={"decision": "approve"})
    assert again.status_code == 409 and len(studio.started) == 1


def test_it_means_the_run_just_made(talk: Talk) -> None:
    held = proposal(talk.say("Run term with 15% more deaths", run_id=BASE))
    run_id = of(talk.decide(held, "approve"), "run")[0]["run_id"]
    (card,) = of(talk.say("What moved?", run_id=BASE), "card")
    assert {source["run_id"] for source in card["sources"]} == {run_id}
    moved_on = of(talk.say("What were the results of this run?", run_id=WORSE), "card")
    assert moved_on[0]["sources"][0]["run_id"] == WORSE


def test_a_declined_proposal_does_not_run(talk: Talk, studio: FakeStudio) -> None:
    held = proposal(talk.say("Run term with 15% more deaths"))
    assert "Nothing was run" in said(talk.decide(held, "decline"))
    assert studio.started == []
    (kept,) = [i for i in talk.replay()[1]["events"] if i["event"] == "proposal"]
    assert kept["data"]["decision"] == "decline"


def test_an_edited_proposal_is_checked_again(talk: Talk, studio: FakeStudio) -> None:
    held = proposal(talk.say("Run term with 15% more deaths"))
    url = f"/api/assistant/proposals/{held['id']}"
    wrong = [held["changes"][0] | {"after": "lots"}]
    refused = talk.http.post(url, json={"decision": "edit", "changes": wrong})
    assert refused.status_code == 422 and "must be a number" in refused.json()["detail"]
    other = [held["changes"][0] | {"path": "setups.0.workspace"}]
    assert talk.http.post(url, json={"decision": "edit", "changes": other}).status_code == 422

    new = proposal(talk.decide(held, "edit", [held["changes"][0] | {"after": "1.2"}]))
    assert new["id"] != held["id"] and new["changes"][0]["after"] == 1.2
    assert studio.started == []
    talk.decide(new, "approve")
    assert studio.started[0]["settings"]["Cases"][0]["Name"] == "Deaths up 20pct"


def test_a_changed_book_is_shown_again_before_it_runs(
    talk: Talk, studio: FakeStudio, assistant: Assistant
) -> None:
    held = proposal(talk.say("Run term with 15% more deaths"))
    assistant.tools._checks.clear()  # as after a restart
    studio.digest = "d2"
    events = talk.decide(held, "approve")
    assert "The book changed" in said(events)
    assert proposal(events)["id"] != held["id"]
    assert studio.started == []


def test_a_book_with_other_policies_is_valued_again_before_a_change(
    talk: Talk, studio: FakeStudio
) -> None:
    studio.digest = "other policies"  # what the check finds now; the finished run had "d1"
    held = proposal(talk.say("Deaths up 10% for women aged 40 to 41"))
    assert "with no changes" in held["summary"]
    events = talk.decide(held, "approve")
    plain, _ = studio.started
    assert not plain.get("tables")
    assert BASE not in {source["run_id"] for source in of(events, "card")[0]["sources"]}


@pytest.mark.parametrize("paths", [("",), ("1", "2"), tuple(map(str, range(20)))])
def test_a_chart_has_a_line_for_each_scenario_and_only_months_that_exist(
    talk: Talk, studio: FakeStudio, monkeypatch: pytest.MonkeyPatch, paths: tuple[str, ...]
) -> None:
    whole = studio.get

    async def get(path: str, /, **params: Any) -> Any:
        if not path.endswith("/series"):
            return await whole(path, **params)
        names = params["columns"] if isinstance(params["columns"], list) else [params["columns"]]
        rows = [(name, month) for name in paths for month in range(13)]
        held: Json = {"Projection_Step": [month for _, month in rows]}
        if paths != ("",):
            held["Scenario"] = [path for path, _ in rows]
        amounts = [100.0 * int(path or 0) + month for path, month in rows]
        return {name: held.get(name, amounts) for name in names if name in held or "_" in name}

    monkeypatch.setattr(studio, "get", get)
    events = talk.say("Show profit over time")
    (card,) = of(events, "card")
    assert card["data"]["x"] == [0, 12]
    lines = card["data"]["lines"]
    assert [line["values"] for line in lines] == [
        [100.0 * int(path or 0), 100.0 * int(path or 0) + 12] for path in paths[:8]
    ]
    if len(paths) > 1:
        assert [line["label"] for line in lines] == [f"Scenario {path}" for path in paths[:8]]
    assert ("first 8 of 20 scenarios" in said(events)) == (len(paths) == 20)


def test_a_change_to_some_ages_edits_a_copy_and_reuses_the_base(
    talk: Talk, studio: FakeStudio
) -> None:
    held = proposal(talk.say("Deaths up 10% for women aged 40 to 41"))
    assert "2 rates change in mortality" in held["summary"]
    events = talk.decide(held, "approve")
    (setup,) = studio.started  # the finished unchanged run is the base
    table = setup["tables"]["mortality"]
    changed = [row for row in table["rows"] if row[2] != 0.001 * row[0]]
    assert changed == [[40, "female", pytest.approx(0.044)], [41, "female", pytest.approx(0.0451)]]
    assert [s["run_id"] for s in of(events, "card")[0]["sources"]][0] == BASE


def test_a_refusal_says_what_would_work(talk: Talk) -> None:
    events = talk.say("What if the stock market falls 20%?")
    assert of(events, "tool")[-1]["status"] == "failed"
    assert "Term does not depend on equity values. You can change: expense" in said(events)
    assert "above 100%" in said(talk.say("Deaths up 1900% for ages 90 to 95"))


def test_unknown_ids_are_refused_plainly(talk: Talk) -> None:
    for path in ("threads/nope", "threads/..%5C..%5Cproviders"):
        assert talk.http.get(f"/api/assistant/{path}").status_code == 404
    answer = talk.http.post("/api/assistant/proposals/nope", json={"decision": "approve"})
    assert answer.status_code == 404 and "Ask for it again" in answer.json()["detail"]


# With a model ---------------------------------------------------------------------------------


class Scripted:
    """A model that says what the test wrote, and keeps what it was sent."""

    tools = True

    def __init__(self, turns: list[Any]) -> None:
        self.turns, self.sent = turns, []  # type: ignore[var-annotated]

    async def stream(
        self, system: str, history: Sequence[Record], tools: Sequence[Tool]
    ) -> AsyncIterator[str | Reply]:
        self.sent.append(json.dumps([system, list(history), [tool.name for tool in tools]]))
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        text, calls = turn if isinstance(turn, tuple) else (turn, [])
        for word in text.split(" "):
            yield f"{word} "
        made = [Call(f"c{n}", name, given) for n, (name, given) in enumerate(calls)]
        yield Reply(text=text, calls=made, by="scripted")


def live(
    studio: FakeStudio, folder: Path, turns: list[Any], tools: Toolbox | None = None
) -> tuple[Talk, Scripted]:
    plugs = Plugs(folder, keys=FileKeys(folder / "k.json"), environment={})
    plugs.save("groq", "m", None, SECRET)
    model = Scripted(turns)
    app = FastAPI()
    held = Assistant(studio, folder, plugs=plugs, model=lambda connection: model, tools=tools)
    app.include_router(router(held))
    return Talk(TestClient(app)), model


def test_a_key_that_is_missing_is_said_once_and_the_chat_goes_on(
    studio: FakeStudio, tmp_path: Path
) -> None:
    talk, model = live(studio, tmp_path, [])
    (tmp_path / "k.json").unlink()
    events = talk.say("deaths up 10%")
    assert "Groq needs its key" in said(events) and of(events, "proposal")
    assert "needs its key" not in said(talk.say("lapses up 10%"))


def test_a_model_uses_tools_and_its_invented_figure_is_removed(
    studio: FakeStudio, tmp_path: Path
) -> None:
    talk, model = live(
        studio,
        tmp_path,
        [
            ("Let me compare them.", [("compare_runs", {})]),
            "Profit fell by 160,000, or 20%. That is 3.2% of premiums. More deaths cost money.",
        ],
    )
    events = talk.say("How did we do?", screen="results")
    assert of(events, "card")[0]["kind"] == "comparison"
    words = said(events)
    assert "Profit fell by 160,000, or 20%." in words and "More deaths cost money." in words
    assert "3.2%" not in words and LEFT_OUT in words
    assert "screen: results" in model.sent[0] and "-160000.0" in model.sent[1]
    assert all(SECRET not in sent for sent in model.sent)


@pytest.mark.parametrize("allowed", [False, True])
def test_the_chat_says_when_single_policies_stay_here(
    studio: FakeStudio, tmp_path: Path, allowed: bool
) -> None:
    turns: list[Any] = [
        ("", [("largest_policies", {})]),
        ("", [("list_runs", {})]),
        "I have not seen them.",
    ]
    talk, _ = live(studio, tmp_path, turns)
    place = "/api/assistant/providers/groq"
    assert talk.http.put(place, json={"model": "m", "policies": allowed}).status_code == 200
    events = talk.say("Which policies changed most?")
    kept = [] if allowed else [{"id": "groq", "name": "Groq", "model": "m"}]
    assert of(events, "kept") == kept and of(events, "card")[0]["kind"] == "table"
    names = [name for name, _ in events if name in ("card", "kept")]
    assert names[:2] == (["card", "card"][: len(names)] if allowed else ["card", "kept"])


def test_a_model_can_only_propose(studio: FakeStudio, tmp_path: Path) -> None:
    changes = {"changes": [{"assumption": "mortality", "multiply_by": 1.15}]}
    talk, model = live(
        studio, tmp_path, [("I will prepare it.", [("propose_run", changes)]), "Profit fell."]
    )
    held = proposal(talk.say("Kill 15% more people, on paper"))
    assert studio.started == [] and len(model.sent) == 1  # the turn waits for the person
    events = talk.decide(held, "approve")
    assert len(studio.started) == 1
    assert of(events, "card") and "Profit fell." in said(events)
    first, second = (json.loads(sent) for sent in model.sent)
    assert second[0] == first[0] and second[2] == first[2]
    assert second[1][: len(first[1])] == first[1]  # history only grows


def test_bad_arguments_go_back_to_the_model(studio: FakeStudio, tmp_path: Path) -> None:
    calls = [("propose_run", None), ("no_such_tool", {}), ("list_runs", {"count": 99})]
    talk, model = live(studio, tmp_path, [("", calls), "I could not do that."])
    events = talk.say("Do something odd")
    assert [step["status"] for step in of(events, "tool")] == ["running", "failed"] * 3
    results = json.loads(model.sent[1])[1][-1]["results"]
    assert [item["error"] for item in results] == [True, True, True]


def test_when_the_model_fails(studio: FakeStudio, tmp_path: Path) -> None:
    down = ModelError("Groq did not accept the key.", "Check it in AI settings.")
    talk, _ = live(studio, tmp_path, [down, down])
    events = talk.say("Compare the last two runs")
    assert of(events, "card") and "without the model" in said(events)
    events = talk.say("Sing to me")
    assert of(events, "error") == [
        {"message": "Groq did not accept the key.", "action": "Check it in AI settings."}
    ]
    assert events[-1] == ("done", {})


def test_tool_descriptions_are_plain_for_small_models() -> None:
    assert [tool.name for tool in TOOLS] == list(SPECS)
    for tool in TOOLS:
        text = json.dumps(tool.schema)
        assert "$ref" not in text and "$defs" not in text and tool.schema["type"] == "object"
