"""One site: the Studio at /, the agents at /api/agents, the assistant at /api/assistant."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from avk.ui.studio import drafts
from avk.ui.studio.server import STATIC as PAGES
from avk.ui.studio.server import create_app as create_studio
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from avk_agents.builder.api import router as builder_router
from avk_agents.builder.builds import Builds, seconds_of, writer
from avk_agents.builder.chat import BuildingAssistant
from avk_agents.builder.loop import Model
from avk_agents.plugs.ask import Make, model_for
from avk_agents.plugs.store import Plugs
from avk_agents.service.identity import PREFIX

from .cards import Json
from .routes import router
from .studio import Studio

__all__ = ["PAGES", "create_site", "opened_site"]

LOCKED = "Open the Studio from the link it printed when it started."


class _Behind:
    """The service of the agents answers under /api/agents, and the Studio everywhere else."""

    def __init__(self, studio: Any, agents: Any) -> None:
        self.studio, self.agents = studio, agents

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        theirs = scope["type"] == "http" and scope["path"].startswith(f"{PREFIX}/")
        await (self.agents if theirs else self.studio)(scope, receive, send)


class _Studio(Studio):
    """The Studio as the assistant sees it, with the products that are enabled now."""

    async def products(self) -> dict[str, Json]:
        self._products = {}
        return await super().products()


def create_site(
    studio_home: Path,
    agents: FastAPI,
    *,
    access_key: str | None = None,
    plugs: Plugs | None = None,
    model: Make = model_for,
    builder: Callable[[], Model] | None = None,
) -> FastAPI:
    """The three parts as one app. With `access_key`, all of them ask for the Studio's cookie.

    `builder` replaces the model that builds products; else the chosen provider's is used."""
    studio = create_studio(studio_home, access_key=access_key)
    folder = studio_home / "assistant"
    folder.mkdir(parents=True, exist_ok=True)
    drafts.make_private(folder)
    held = plugs or Plugs(folder)
    drafts.make_private(studio_home / "builds")
    builds = Builds(
        studio_home,
        model=builder or (lambda: writer(held, model)),
        seconds=None if builder else lambda: seconds_of(held, model),
    )
    shared = _Studio(studio, studio_home, access_key)
    assistant = BuildingAssistant(shared, folder, builds, plugs=held, model=model)

    async def add_book(build_id: str) -> None:
        """A product that is in use gets an invented book, ready to run."""
        name, book = await run_in_threadpool(builds.book, build_id)
        await shared.post("/api/workspaces", {"name": name, "folder": str(book)})

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with agents.router.lifespan_context(agents):
            yield
            builds.stop()

    site = FastAPI(title="AVK", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    site.state.assistant = assistant

    @site.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Awaitable[Any]]) -> Any:
        """The Studio's own rule, for the assistant and the agents too."""
        if drafts.allowed(request, studio_home, access_key):
            return await call_next(request)
        return JSONResponse({"detail": LOCKED}, status_code=401)

    site.include_router(router(assistant))
    site.include_router(builder_router(builds, add_book))

    site.mount("/", _Behind(studio, agents))
    return site


def opened_site(home: Path, agents: FastAPI, host: str, port: int) -> tuple[FastAPI, str]:
    """The site with the Studio's access key, and the link that opens it."""
    key = drafts.access_key(home)
    shown = f"[{host}]" if ":" in host else host
    # The key follows "#", which a browser never sends to a server or writes to its log.
    return create_site(home, agents, access_key=key), f"http://{shown}:{port}/#key={key}"
