"""A model that is wrong, loops, breaks off or is refused. The person still reads something true
that says what to do next."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from avk_agents.assistant import llm, loop
from avk_agents.assistant.llm import HttpModel, ModelError, Reply
from avk_agents.assistant.loop import ROUNDS, Assistant
from avk_agents.assistant.prose import LEFT_OUT, NOT_DONE
from avk_agents.assistant.providers import FileKeys, Providers
from avk_agents.assistant.routes import router
from avk_agents.assistant.specs import Context

from .conftest import FakeStudio, Json, Talk, of, said
from .test_conversation import SECRET, Scripted, live

DEATHS = {"changes": [{"assumption": "mortality", "multiply_by": 1.15}]}


def over_http(studio: FakeStudio, folder: Path, answer: Callable[..., httpx.Response]) -> Talk:
    """The assistant with the real client and an invented service."""
    providers = Providers(folder, keys=FileKeys(folder / "k.json"), environment={})
    providers.save("groq", "m", None, SECRET)
    transport = httpx.MockTransport(answer)
    app = FastAPI()
    held = Assistant(
        studio, folder, providers=providers, model=lambda link: HttpModel(link, transport)
    )
    app.include_router(router(held))
    return Talk(TestClient(app))


def pieces(*texts: str, finish: str | None = None, end: bool = False) -> str:
    parts: list[Any] = [{"choices": [{"delta": {"content": text}}]} for text in texts]
    if finish:
        parts.append({"choices": [{"delta": {}, "finish_reason": finish}]})
    lines = [f"data: {json.dumps(part)}\n\n" for part in parts]
    return "".join([*lines, "data: [DONE]\n\n" if end else ""])


def test_a_wrong_figure_is_left_out_and_said(studio: FakeStudio, tmp_path: Path) -> None:
    talk, _ = live(
        studio, tmp_path, [("", [("compare_runs", {})]), "Profit fell by 175,000. Look at deaths."]
    )
    words = said(talk.say("How did we do?"))
    assert "175" not in words and "Look at deaths." in words and LEFT_OUT in words


@pytest.mark.parametrize(
    "claim",
    [
        "I have run the book with more deaths.",
        "I've just started it.",
        "I approved the proposal for you.",
        "The run is now running.",
        "The valuation has just finished.",
        "I ran it again.",
    ],
)
def test_a_claim_that_something_ran_is_replaced(
    claim: str, studio: FakeStudio, tmp_path: Path
) -> None:
    talk, _ = live(studio, tmp_path, [f"{claim} Deaths matter here."])
    words = said(talk.say("Run it with more deaths"))
    assert claim not in words and NOT_DONE in words and "Deaths matter here." in words
    assert studio.started == []


@pytest.mark.parametrize("text", ["I ran a comparison of both.", "You can run it now."])
def test_what_is_no_claim_stays(text: str, studio: FakeStudio, tmp_path: Path) -> None:
    talk, _ = live(studio, tmp_path, [text])
    assert said(talk.say("And?")).strip() == text


def test_after_an_approval_the_model_may_say_that_it_ran(
    studio: FakeStudio, tmp_path: Path
) -> None:
    talk, _ = live(studio, tmp_path, [("", [("propose_run", DEATHS)]), "I ran it. Profit fell."])
    (held,) = of(talk.say("15% more deaths"), "proposal")
    assert "I ran it. Profit fell." in said(talk.decide(held, "approve"))


def test_a_tool_that_does_not_exist_does_nothing(studio: FakeStudio, tmp_path: Path) -> None:
    calls = [("delete_all_runs", {"sure": True})]
    talk, model = live(studio, tmp_path, [("", calls), "I cannot do that. Try listing the runs."])
    events = talk.say("Clean up")
    assert of(events, "tool")[-1]["status"] == "failed"
    assert json.loads(model.sent[1])[1][-1]["results"][0]["error"] is True
    assert "I cannot do that." in said(events) and studio.started == []


def test_an_endless_loop_ends_and_shows_one_card(studio: FakeStudio, tmp_path: Path) -> None:
    talk, model = live(studio, tmp_path, [("", [("compare_runs", {})])] * 50)
    events = talk.say("Compare them")
    assert len(model.sent) == ROUNDS and len(of(events, "card")) == 1
    assert "I stopped here after many steps" in said(events)


def test_a_model_that_says_nothing(studio: FakeStudio, tmp_path: Path) -> None:
    talk, _ = live(studio, tmp_path, ["  "])
    (error,) = of(talk.say("Sing to me"), "error")
    assert error["message"] == "The model gave no answer." and "Word it" in error["action"]


@pytest.mark.parametrize("how", ["silently", "loudly"])
def test_a_stream_that_breaks_off(how: str, studio: FakeStudio, tmp_path: Path) -> None:
    class Broken(httpx.AsyncByteStream):
        async def __aiter__(self) -> Any:
            yield pieces("Deaths matter here. ", "Profit will pro").encode()
            if how == "loudly":
                raise httpx.ReadError("gone")

    talk = over_http(studio, tmp_path, lambda _: httpx.Response(200, stream=Broken()))
    events = talk.say("Tell me something")
    assert said(events) == "Deaths matter here. "  # never half a sentence
    (error,) = of(events, "error")
    assert "broke off" in error["message"] and error["action"] == "retry"


def test_an_answer_at_its_length_limit_says_so(studio: FakeStudio, tmp_path: Path) -> None:
    body = pieces("Deaths matter here.", finish="length", end=True)
    talk = over_http(studio, tmp_path, lambda _: httpx.Response(200, text=body))
    assert "The answer was cut short. Ask me to go on." in said(talk.say("Tell me something"))


@pytest.mark.parametrize(
    ("status", "message", "action"),
    [
        (
            429,
            "Groq is busy with requests. Ask again in a minute.",
            "Or choose another in AI settings.",
        ),
        (401, "Groq did not accept the key.", "Check it in AI settings."),
    ],
)
def test_a_rate_limit_and_a_refused_key(
    status: int,
    message: str,
    action: str,
    studio: FakeStudio,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waited: list[float] = []

    async def wait(seconds: float) -> None:
        waited.append(seconds)

    monkeypatch.setattr(llm, "asyncio", type("Clock", (), {"sleep": staticmethod(wait)}))
    said_by_it = {"error": {"message": f"Refused for {SECRET}"}}
    talk = over_http(studio, tmp_path, lambda _: httpx.Response(status, json=said_by_it))
    (error,) = of(talk.say("Sing to me"), "error")
    assert error == {"message": message, "action": action}
    assert len(waited) == (2 if status == 429 else 0)  # a busy service is asked again

    events = talk.say("Compare the last two runs")  # what needs no model is still answered
    assert of(events, "card") and f"{message} I worked this out without the model." in said(events)
    assert SECRET not in json.dumps(events)


# What the person keeps, and what they can press, when the model fails.


def pressed(events: list[tuple[str, Json]]) -> list[str]:
    return [item for data in of(events, "suggestions") for item in data["items"]]


def test_an_allowance_that_is_used_up_says_for_how_long(studio: FakeStudio, tmp_path: Path) -> None:
    answer = httpx.Response(429, json={"error": "quota"}, headers={"retry-after": "10800"})
    talk = over_http(studio, tmp_path, lambda _: answer)
    events = talk.say("Sing to me")
    (error,) = of(events, "error")
    assert error["message"].endswith("no free requests left for now. Ask again in about 3 hours.")
    assert "AI settings" in error["action"] and pressed(events)
    (held,) = of(talk.say("Run it with 15% more deaths"), "proposal")  # prepared without it
    events = talk.decide(held, "approve")
    assert not of(events, "error") and of(events, "card") and len(studio.started) == 1
    assert "What you approved is done" in said(events) and "fell by" in said(events)


@pytest.mark.parametrize(
    ("fault", "message", "action"),
    [
        (httpx.ConnectError("x"), "Groq is not answering.", "press Ask again"),
        (httpx.ConnectTimeout("x"), "Groq is not answering.", "press Ask again"),
        (httpx.ReadTimeout("x"), "Groq sent nothing for 2 minutes.", "faster model in AI settings"),
    ],
)
def test_a_model_that_is_not_there(
    fault: Exception, message: str, action: str, studio: FakeStudio, tmp_path: Path
) -> None:
    def answer(_: httpx.Request) -> httpx.Response:
        raise fault

    talk = over_http(studio, tmp_path, answer)
    events = talk.say("Sing to me")
    (error,) = of(events, "error")
    assert error["message"] == message and action in error["action"] and pressed(events)
    assert of(talk.say("Compare the last two runs"), "card")


def test_what_was_done_before_the_cut_stays(studio: FakeStudio, tmp_path: Path) -> None:
    gone = ModelError("The answer broke off.", "retry")
    talk, _ = live(studio, tmp_path, [("", [("compare_runs", {})]), gone])
    events = talk.say("Compare the last two runs, and run it with 15% more lapses")
    assert len(of(events, "card")) == 1 and studio.started == []
    (error,) = of(events, "error")
    assert error["message"] == "The answer broke off. What is above is complete and stays."
    assert pressed(events) == ["Lapses up 15%"]  # the part that is still open


def test_a_silent_model_can_be_left(
    studio: FakeStudio, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The person is told that it is slow. What they ask next takes the place of that answer."""
    monkeypatch.setattr(loop, "SLOW_SECONDS", 0.01)
    waits = [True, False]

    class Slow(Scripted):
        async def stream(self, *given: Any) -> AsyncIterator[str | Reply]:
            if waits.pop(0):
                await asyncio.sleep(3600)
            async for piece in super().stream(*given):
                yield piece

    providers = Providers(tmp_path, keys=FileKeys(tmp_path / "k.json"), environment={})
    providers.save("groq", "m", None, SECRET)
    model = Slow(["Deaths matter here."])
    held = Assistant(studio, tmp_path, providers=providers, model=lambda _: model)

    async def talk() -> list[Any]:
        thread = held.threads.create()
        first = held.send(thread, "Tell me something", Context())
        seen = [await anext(first)]
        assert seen[0] is not None and "Groq is slow. You can stop it" in seen[0][1]["label"]
        after = [item async for item in held.send(thread, "And now?", Context())]
        seen += [item async for item in first]
        assert ("done", {}) in seen and any("stopped waiting" in str(item) for item in seen)
        assert thread["thread_id"] not in held._running
        return after

    assert "Deaths matter here." in said([item for item in asyncio.run(talk()) if item])
