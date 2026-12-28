"""The assistant's HTTP API, under /api/assistant."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from avk_agents.plugs.ask import model_for
from avk_agents.plugs.plug import PlugError
from avk_agents.plugs.store import REFUSES, TASKS, Jobs, Second
from avk_agents.plugs.talk import ModelError, Need, test_connection
from avk_agents.plugs.tasks import attempt

from .cards import Json, NotFound
from .loop import Assistant, Busy, Event, encode
from .specs import Context

PAGE = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    "X-Content-Type-Options": "nosniff",
}
STILL_ANSWERING = "The last message is still being answered. Wait for it to finish."


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProviderChoice(Body):
    model: str = Field(max_length=200)  # empty for a tool that chooses its own
    base_url: str | None = Field(None, max_length=500)
    api_key: SecretStr | None = None
    policies: bool | None = None
    minutes: float | None = Field(None, gt=0, le=240)
    dollars: float | None = Field(None, gt=0, le=1000)


class JobChoice(Body):
    write: str = Field("", max_length=40)
    explain: str = Field("", max_length=40)
    check: list[str] = Field([], max_length=8)
    second: Second = "fresh"


class OpenPage(BaseModel):
    """What the person has open. The screen may send more than is used here."""

    screen: str | None = None
    workspace_id: str | None = None
    run_id: str | None = None
    other_run_id: str | None = None
    product: str | None = None


class Message(Body):
    text: str = Field(min_length=1, max_length=8000)
    context: OpenPage | None = None


class ProposedChange(BaseModel):
    label: str = ""
    path: str
    before: Any = None
    after: Any = None


class Decision(Body):
    decision: Literal["approve", "edit", "decline"]
    changes: list[ProposedChange] | None = None


def router(assistant: Assistant) -> APIRouter:
    routes = APIRouter(prefix="/api/assistant")
    threads, plugs = assistant.threads, assistant.plugs

    def thread(thread_id: str) -> Json:
        held = threads.load(thread_id)
        if held is None:
            raise HTTPException(404, "That conversation is no longer here. Start a new one.")
        return held

    async def lines(events: AsyncIterator[Event | None]) -> AsyncIterator[str]:
        async for item in events:
            yield encode(item)

    def stream(events: AsyncIterator[Event | None]) -> StreamingResponse:
        headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
        return StreamingResponse(lines(events), media_type="text/event-stream", headers=headers)

    @routes.get("/status")
    async def status() -> Json:
        assistant.warm()
        return assistant.status()

    # Providers. A key goes in and is never sent back. -------------------------------------------

    @routes.get("/providers")
    async def listing() -> list[Json]:
        return await plugs.listing()

    @routes.put("/providers/{provider_id}")
    async def choose(provider_id: str, body: ProviderChoice) -> Json:
        key = body.api_key.get_secret_value() if body.api_key else None
        try:
            more = body.model_dump(include={"policies", "minutes", "dollars"}, exclude_none=True)
            plugs.save(provider_id, body.model, body.base_url, key, **more)
        except PlugError as error:
            raise HTTPException(422, str(error)) from error
        return assistant.status()

    @routes.get("/jobs")
    async def jobs() -> Json:
        """Who writes, explains and checks, and who can be chosen."""
        return plugs.sharing()

    @routes.put("/jobs")
    async def share(body: JobChoice) -> Json:
        try:
            plugs.give(Jobs(body.write, body.explain, tuple(body.check), body.second))
        except PlugError as error:
            raise HTTPException(422, str(error)) from error
        return plugs.sharing()

    @routes.post("/providers/{provider_id}/test")
    async def test(provider_id: str) -> Json:
        started = time.perf_counter()
        try:
            connection = plugs.connection(provider_id)
            if connection is None:
                missing = plugs.missing(provider_id)
                raise PlugError(missing or "Choose a model for this provider first.")
            await test_connection(model_for(connection, Need("test", fetch=True)))
        except (PlugError, ModelError) as error:
            told = error.told if isinstance(error, ModelError) else str(error)
            return {"ok": False, "message": told, "latency_ms": None}
        took = round((time.perf_counter() - started) * 1000)
        message = "It answered."
        if not connection.tools:
            message += " This model has no tool calls, so the assistant asks it in plain text."
        tasks = plugs.tasks(connection.plug)
        return {"ok": True, "message": message, "latency_ms": took, "tasks": tasks}

    @routes.post("/providers/{provider_id}/tasks/{task}")
    async def try_task(provider_id: str, task: str) -> Json:
        """One of the five small tasks that decide which jobs an AI is offered for."""
        connection = plugs.connection(provider_id)
        if connection is None or task not in TASKS:
            raise HTTPException(404, plugs.missing(provider_id) or "There is no such task.")
        try:
            why = await asyncio.to_thread(attempt, task, connection)
        except ModelError as error:
            raise HTTPException(422, error.told) from error
        plugs.note_task(connection.plug, task, why)
        return {"ok": not why, "why": why}

    @routes.post("/providers/{provider_id}/accept")
    async def accept(provider_id: str) -> Json:
        """The person lets a tool work that did not stay in its folder."""
        plug = plugs.held().get(provider_id)
        if plug is None or not plugs.tried(plug).get(REFUSES):
            raise HTTPException(404, "There is nothing to accept.")
        plugs.accept(plug)
        return plugs.sharing()

    @routes.delete("/providers/{provider_id}")
    async def forget(provider_id: str) -> Json:
        try:
            plugs.forget(provider_id)
        except PlugError as error:
            raise HTTPException(404, str(error)) from error
        return assistant.status()

    # Reports: written pages, for this person's browser or to send on ------------------------------

    @routes.get("/reports/{report_id}")
    async def report(report_id: str, download: bool = False) -> FileResponse:
        path = assistant.tools.reports / f"{report_id}.html"
        if not report_id.isalnum() or not path.is_file():
            raise HTTPException(404, "That report is no longer here. Ask for it again.")
        name = assistant.tools.file_name(report_id) if download else None
        return FileResponse(path, media_type="text/html", filename=name, headers=PAGE)

    # Conversations -----------------------------------------------------------------------------

    @routes.post("/threads")
    async def create() -> Json:
        return {"thread_id": threads.create()["thread_id"]}

    @routes.get("/threads")
    async def all_threads() -> list[Json]:
        return threads.listing()

    @routes.get("/threads/{thread_id}")
    async def replay(thread_id: str) -> Json:
        return {"messages": thread(thread_id)["messages"]}

    @routes.post("/threads/{thread_id}/messages")
    async def send(thread_id: str, body: Message) -> StreamingResponse:
        page = body.context.model_dump() if body.context else {}
        try:
            return stream(assistant.send(thread(thread_id), body.text.strip(), Context(**page)))
        except Busy as error:
            raise HTTPException(409, STILL_ANSWERING) from error

    @routes.post("/proposals/{proposal_id}")
    async def decide(proposal_id: str, body: Decision) -> StreamingResponse:
        proposal = assistant.tools.load(proposal_id)
        if proposal is None:
            raise HTTPException(404, "That proposal is no longer here. Ask for it again.")
        if proposal["state"] != "open":
            raise HTTPException(409, f"This was already {proposal['state']}. Ask for a new one.")
        changes = [item.model_dump() for item in body.changes] if body.changes else None
        try:
            held = thread(proposal["thread_id"])
            return stream(assistant.decide(proposal, held, body.decision, changes))
        except NotFound as error:
            raise HTTPException(422, str(error)) from error
        except Busy as error:
            raise HTTPException(409, STILL_ANSWERING) from error

    return routes
