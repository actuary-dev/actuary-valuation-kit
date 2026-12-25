"""An app that is prepared while the site around it already answers.

The Agent Console loads thousands of modules and may have documents to index, and most people open
the Studio first. A request for the Console waits until it is there.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

log = logging.getLogger(__name__)
FAILED = "The Agent Console did not start. The window where AVK runs says why."


def later(load: Callable[[], object], make: Callable[[], FastAPI]) -> FastAPI:
    """`load` runs in a thread of its own; `make` then builds the app on the event loop."""
    ready = asyncio.Event()
    app: ASGIApp = JSONResponse({"detail": FAILED}, status_code=503)

    async def prepare(leave: asyncio.Event) -> None:
        nonlocal app
        try:
            await asyncio.to_thread(load)
            made = make()
            async with made.router.lifespan_context(made):
                app = made
                ready.set()
                await leave.wait()
        except Exception:
            log.exception("The Agent Console did not start")
        finally:
            ready.set()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        leave = asyncio.Event()
        task = asyncio.create_task(prepare(leave))
        yield
        leave.set()
        await task

    async def when_ready(scope: Scope, receive: Receive, send: Send) -> None:
        await ready.wait()
        await app(scope, receive, send)

    front = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    front.mount("/", when_ready)
    return front
