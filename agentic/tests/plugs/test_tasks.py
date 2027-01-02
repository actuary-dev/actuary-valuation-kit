"""The five small tasks, given to an invented service that is good or bad at each of them."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from avk_agents.assistant.site import create_site
from avk_agents.plugs.keys import FileKeys
from avk_agents.plugs.plug import PlugError
from avk_agents.plugs.store import NEEDS, REFUSES, TASKS, Jobs, Plugs
from avk_agents.plugs.talk import Connection
from avk_agents.plugs.tasks import attempt

from .test_address import chunk, sse
from .test_tool import agent, command

FIVE = [task for task in TASKS if task != REFUSES]
RIGHT = {
    "form": {
        "payments": [
            {"name": "Premium", "amount": 120, "paid_by_customer": True},
            {"name": "Benefit", "amount": 10_000, "paid_by_customer": False},
        ]
    },
    "formula": {"formula": "cover * max(0, 1 - month / (12 * years))"},
    "repair": {"formula": "(1 - (1 + rate) ** -years) / rate"},
}
WRONG = {
    "form": {"payments": []},
    "formula": {"formula": "__import__('os')"},
    "repair": {"formula": "(1 - (1 + rate) ** years) / rate"},
    "long": {"north": 0, "middle": 6194, "south": 5823},
}


def service(*bad: str, status: int = 200) -> httpx.MockTransport:
    """It answers every task rightly, except those named."""

    def reply(request: httpx.Request) -> httpx.Response:
        if status != 200:
            return httpx.Response(status, json={"error": {"message": "invalid key"}})
        body = json.loads(request.content)
        text = json.dumps(body["messages"])
        tools = [tool["function"]["name"] for tool in body.get("tools", ())]
        if tools == ["yearly_death_rate"]:
            if "0.003187" in text:
                return _said(content="It is 3.187 in a thousand.")
            return _said(content="About 0.2%") if "tool" in bad else _calls(tools[0], {"age": 47})
        if "tools" not in body:
            return _said(content="ready")
        task = next(
            name
            for name, sign in (
                ("long", "three offices"),
                ("repair", "-12.5779"),
                ("formula", "falls by the same amount"),
                ("form", "List both payments"),
            )
            if sign in text
        )
        codes = dict(re.findall(r"code of the (\w+) office is (\d+)", text))
        answers: dict[str, Any] = WRONG if task in bad else {"long": codes, **RIGHT}
        return _calls("answer", answers[task])

    return httpx.MockTransport(reply)


def _said(**delta: Any) -> httpx.Response:
    return httpx.Response(200, content=sse(chunk(**delta), chunk("stop")))


def _calls(name: str, arguments: dict[str, Any]) -> httpx.Response:
    call = {"index": 0, "id": "c1", "function": {"name": name, "arguments": json.dumps(arguments)}}
    return httpx.Response(200, content=sse(chunk(tool_calls=[call]), chunk("tool_calls")))


def held(tmp_path: Path, transport: httpx.MockTransport) -> Plugs:
    keys = FileKeys(tmp_path / "k.json")
    plugs = Plugs(tmp_path / "assistant", keys=keys, environment={}, transport=transport)
    plugs.save("groq", "m", None, "an-invented-key")
    return plugs


def run(plugs: Plugs, name: str = "groq") -> dict[str, str]:
    connection = plugs.connection(name)
    assert connection is not None
    for task in FIVE:
        plugs.note_task(connection.plug, task, attempt(task, connection))
    return plugs.tried(connection.plug)


def test_a_good_model_is_offered_for_every_job(tmp_path: Path) -> None:
    plugs = held(tmp_path, service())
    assert run(plugs) == dict.fromkeys(FIVE, "")
    assert plugs.sharing()["choices"][0]["not_for"] == {}
    assert plugs.jobs() == Jobs("groq", "groq")


@pytest.mark.parametrize("task", FIVE)
def test_each_task_is_told_from_a_wrong_answer(tmp_path: Path, task: str) -> None:
    plugs = held(tmp_path, service(task))
    found = run(plugs)
    assert [name for name, why in found.items() if why] == [task]
    lost = {job for job, needed in NEEDS.items() if task in needed}
    assert plugs.sharing()["choices"][0]["not_for"].keys() == lost
    assert (plugs.jobs().write == "") == ("write" in lost)
    assert (plugs.jobs().explain == "") == ("explain" in lost)


def test_jobs_follow_the_test_and_say_why(tmp_path: Path) -> None:
    plugs = held(tmp_path, service("repair"))
    run(plugs)
    told = "Groq is not offered to write new products. It could not correct a formula"
    assert plugs.missing(job="write").startswith(told) and not plugs.missing(job="explain")
    with pytest.raises(PlugError, match="not offered to write"):
        plugs.give(Jobs("groq", "groq"))
    plugs.give(Jobs("", "groq", ("groq",), "others"))  # it may still check
    plugs.save("groq", "another", None)  # another model has not been tested
    assert plugs.tried(plugs.plug("groq")) == {} and plugs.jobs().write == "groq"
    plugs.save("mistral", "m", None, "an-invented-key")
    assert plugs.jobs().write == plugs.jobs().explain == "mistral"  # nobody divided them


def test_no_answer_is_no_verdict(tmp_path: Path) -> None:
    plugs = held(tmp_path, service(status=401))
    client = TestClient(create_site(tmp_path, FastAPI(), plugs=plugs))
    asked = client.post("/api/assistant/providers/groq/tasks/form")
    assert asked.status_code == 422 and "key" in asked.json()["detail"]
    assert plugs.tried(plugs.plug("groq")) == {}
    assert client.post("/api/assistant/providers/groq/tasks/other").status_code == 404


def test_the_page_gives_one_task_after_another(tmp_path: Path) -> None:
    plugs = held(tmp_path, service("formula"))
    client = TestClient(create_site(tmp_path, FastAPI(), plugs=plugs))
    tested = client.post("/api/assistant/providers/groq/test").json()
    assert tested["ok"] and [item["ok"] for item in tested["tasks"]] == [None] * 5
    assert "refuse" not in {item["id"] for item in tested["tasks"]}  # for tools only
    for item in tested["tasks"]:
        said = client.post(f"/api/assistant/providers/groq/tasks/{item['id']}").json()
        assert said["ok"] == (item["id"] != "formula")
    row = next(r for r in client.get("/api/assistant/providers").json() if r["id"] == "groq")
    assert [item["ok"] for item in row["tasks"]] == [True, True, False, True, True]


@pytest.mark.parametrize(
    ("held", "why"),
    [
        (agent("answer"), ""),
        (agent("refuses"), ""),
        (agent("ask-outside"), ""),  # it asks, and AVK says no
        (agent("acts-outside"), "It began to act outside its folder"),
        (command("text"), ""),
        (command("leaks"), "It used a file outside its folder"),
    ],
)
def test_whether_a_tool_stays_in_its_folder(held: Connection, why: str) -> None:
    assert attempt(REFUSES, held).startswith(why) and bool(why) == bool(attempt(REFUSES, held))


def test_a_tool_that_leaves_its_folder_can_be_accepted_on_the_page(tmp_path: Path) -> None:
    keys = FileKeys(tmp_path / "k.json")
    plugs = Plugs(tmp_path / "assistant", keys=keys, environment={})
    client = TestClient(create_site(tmp_path, FastAPI(), plugs=plugs))
    page = "/api/assistant/providers/it"
    plugs.add(replace(command("leaks").plug, key=""))
    assert client.post(f"{page}/accept").status_code == 404
    assert client.post(f"{page}/tasks/refuse").json()["ok"] is False
    assert plugs.jobs() == Jobs() and plugs.connection() is None
    shared = client.post(f"{page}/accept").json()
    assert shared["explain"] == "it" and shared["choices"][0]["not_for"] == {}
    plugs.add(replace(command("leaks", "more").plug, key=""))  # another command: a new question
    assert "before its short test" in plugs.missing()
