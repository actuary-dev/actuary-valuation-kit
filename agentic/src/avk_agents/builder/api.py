"""The builder's part of the assistant's HTTP interface, under /api/assistant."""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Header, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from avk_agents.builder.builds import BuildError, Builds

PAUSE = 0.4  # seconds between two looks for new events
QUIET = 15.0  # seconds after which an open stream says that it is still there


class Brief(BaseModel):
    brief: str
    thread_id: str | None = None


class Text(BaseModel):
    text: str = ""


def router(builds: Builds, enabled: Callable[[str], Awaitable[Any]] | None = None) -> APIRouter:
    """The builder's paths. `enabled` is called with a build once the person uses its product."""
    routes = APIRouter(prefix="/api/assistant/builds")

    async def do[T](call: Callable[..., T], *given: Any) -> T:
        try:
            return await run_in_threadpool(call, *given)
        except BuildError as error:
            raise HTTPException(error.status, str(error)) from error

    @routes.post("")
    async def start(request: Brief) -> dict[str, Any]:
        return {"build_id": await do(builds.start, request.brief, request.thread_id)}

    @routes.get("")
    async def listed() -> dict[str, Any]:
        return {"builds": await do(builds.listed)}

    @routes.get("/{build_id}")
    async def shown(build_id: str) -> dict[str, Any]:
        return await do(builds.shown, build_id)

    @routes.get("/{build_id}/diff")
    async def diff(build_id: str) -> dict[str, Any]:
        return {"diff": await do(builds.diff, build_id)}

    @routes.get("/{build_id}/events")
    async def events(
        build_id: str, last_event_id: Annotated[str | None, Header()] = None
    ) -> StreamingResponse:
        await do(builds.state, build_id)
        seen = int(last_event_id) if last_event_id and last_event_id.isdecimal() else 0

        async def stream(seen: int) -> AsyncIterator[str]:
            quiet = 0.0
            while True:
                # Read the status first: an event told before the end is then never missed.
                ended = builds.state(build_id).status != "running"
                for event in builds.events(build_id, seen):
                    seen, quiet = event["id"], 0.0
                    data = json.dumps(event["data"])
                    yield f"id: {seen}\nevent: {event['event']}\ndata: {data}\n\n"
                if ended:
                    return
                await asyncio.sleep(PAUSE)
                quiet += PAUSE
                if quiet >= QUIET:
                    quiet = 0.0
                    yield ": still working\n\n"

        return StreamingResponse(stream(seen), media_type="text/event-stream")

    @routes.post("/{build_id}/enable")
    async def enable(build_id: str) -> dict[str, Any]:
        await do(builds.enable, build_id)
        if enabled is not None:
            await enabled(build_id)
        return await do(builds.shown, build_id)

    @routes.post("/{build_id}/discard")
    async def discard(build_id: str) -> dict[str, Any]:
        await do(builds.discard, build_id)
        return await do(builds.shown, build_id)

    @routes.post("/{build_id}/revise")
    async def revise(build_id: str, request: Text) -> dict[str, Any]:
        await do(builds.revise, build_id, request.text)
        return await do(builds.shown, build_id)

    return routes
