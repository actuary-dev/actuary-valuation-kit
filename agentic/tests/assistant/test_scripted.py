"""Conversations with a scripted model: what the person ends up with after each message."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from avk_agents.assistant import scoring
from avk_agents.assistant.llm import ModelError
from avk_agents.assistant.specs import SPECS

from .conftest import FakeStudio, Json, of, said
from .test_conversation import live

TALKS = yaml.safe_load(scoring.REQUESTS.with_name("scripted.yaml").read_text(encoding="utf-8"))
RIGHT, ASKED, WRONG, SILENT = "right", "asked", "wrong", "silent"


def replies(script: list[Any]) -> list[Any]:
    """The script of a turn. A model that has nothing left to say only ends its turn."""
    made: list[Any] = []
    for item in script:
        if item == "error":
            made.append(ModelError("The model is busy.", "Try again."))
        else:
            made.append(item if isinstance(item, str) else ("", list(item.items())))
    return [*made, "That is all.", "That is all."]


def ends(want: Any, events: list[tuple[str, Json]], plans: list[Json]) -> str:
    """What the person got for one message."""
    if plans:
        given = plans[-1]["args"].get("changes") or []
        given = [{k: v for k, v in change.items() if v is not None} for change in given]
        return RIGHT if len(plans) == 1 and given == want else WRONG
    items = [item for data in of(events, "suggestions") for item in data["items"]]
    if want == "answer":
        return RIGHT if of(events, "card") or said(events).strip() else SILENT
    told = "Nothing" in said(events) or "?" in said(events)
    if not (told and items):
        return SILENT
    return RIGHT if want == "ask" else ASKED


def play(talk_: Json, studio: FakeStudio, folder: Path) -> list[tuple[str, str]]:
    talk, model = live(studio, folder, [])
    found = []
    for turn in talk_["turns"]:
        model.turns = replies(turn["model"])
        events = talk.say(turn["say"])
        shown = of(events, "proposal")
        plans = [_plan(folder, held["id"]) for held in shown]
        how = ends(turn["want"], events, plans)
        used = [plan["tool"] for plan in plans]
        if "approve" in turn and how == RIGHT:
            model.turns = replies(turn["approve"])
            waiting, after = shown[-1], []
            for _ in range(3):  # a later part may need an approval of its own
                events = talk.decide(waiting, "approve")
                after += events
                new = of(events, "proposal")
                used += [_plan(folder, held["id"])["tool"] for held in new]
                if not new:
                    break
                waiting = new[-1]
            labels = {data["label"] for data in of(after, "tool")}
            used += [name for name, spec in SPECS.items() if spec[1] in labels]
            if missing := [tool for tool in turn.get("then", ()) if tool not in used]:
                how = SILENT if "Still open" not in said(after) else ASKED
                found.append((how, f"{turn['say']} -> {missing} missing: {said(after)[-150:]}"))
                continue
        found.append((how, f"{turn['say']} -> {plans and plans[-1]['args']} {said(events)[:150]}"))
    return found


def _plan(folder: Path, proposal: str) -> Json:
    (path,) = folder.rglob(f"{proposal}.json")
    return dict(json.loads(path.read_text(encoding="utf-8"))["plan"])


@pytest.mark.parametrize("talk", TALKS, ids=lambda talk: str(talk["name"]))
def test_every_message_ends_well(talk: Json, studio: FakeStudio, tmp_path: Path) -> None:
    assert [what for how, what in play(talk, studio, tmp_path) if how != RIGHT] == []
