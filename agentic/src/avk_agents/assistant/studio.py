"""The assistant's way into the Studio: its HTTP API, called in the same process.

Everything the assistant reads or starts goes through here, so a run it starts is checked,
approved and recorded exactly like one started on the screens.
"""

from __future__ import annotations

import asyncio
import re
import tempfile
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import polars as pl
from avk import api
from avk.ui.studio import results

from .cards import Json
from .opening import Allowed, NotOpen, outside, strangers

POLL_SECONDS = 0.4
FINISHED = ("completed", "failed", "stopped", "interrupted")


class StudioError(Exception):
    """The Studio refused: its own words."""

    def __init__(self, message: str, status: int = 0) -> None:
        self.message = re.sub(r"^\w*Error: ", "", message)
        self.status = status
        super().__init__(self.message)


def _detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    return detail if isinstance(detail, str) else "The Studio could not do that."


class Session:
    """One set of cookies. The Studio keeps one checked setup per run file in a session, so
    each proposal gets its own."""

    def __init__(self, app: Any, access_key: str | None) -> None:
        self._http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1", timeout=None
        )
        self._key, self._open = access_key, False

    async def _call(self, method: str, path: str, **options: Any) -> httpx.Response:
        if not self._open:
            self._open = True
            if self._key is not None:
                await self._http.post("/api/access", json={"key": self._key})
            await self._http.get("/api/session")
        response = await self._http.request(method, path, **options)
        if response.status_code >= 400:
            raise StudioError(_detail(response), response.status_code)
        return response

    async def get(self, path: str, /, **params: Any) -> Any:
        given = {key: value for key, value in params.items() if value is not None}
        return (await self._call("GET", path, params=given)).json()

    async def post(self, path: str, body: Json) -> Any:
        return (await self._call("POST", path, json=body)).json()

    async def download(self, run_id: str, path: str, target: Path) -> Path:
        response = await self._call(
            "GET", f"/api/runs/{quote(run_id)}/download?path=output/{quote(path)}"
        )
        target.write_bytes(response.content)
        return target

    async def rows(self, run_id: str, path: str, *only: pl.Expr) -> pl.DataFrame:
        """The rows of a result file, or those that `only` keeps."""
        with tempfile.TemporaryDirectory(prefix="avk-result-") as folder:
            target = Path(folder) / f"result{Path(path).suffix}"
            await self.download(run_id, path, target)
            return results.scan(target).filter(*only).collect()

    async def check(self, setup: Json) -> Json:
        """Freeze a setup and wait until the engine has checked it."""
        seen: Json = await self.post("/api/scopes", {"setup": setup})
        while seen["state"] == "checking":
            await asyncio.sleep(POLL_SECONDS)
            seen = await self.get(f"/api/scopes/{seen['id']}")
        if seen["state"] != "ready":
            raise StudioError(seen.get("error") or "The check did not finish. Try again.")
        return seen

    async def start(self, scope: str, digest: str, setup: Json) -> Json:
        """Approve what was checked, and nothing else, and start it."""
        await self.post(
            f"/api/scopes/{scope}/approve",
            {"digest": digest, "by": "Approved in the assistant", "setup": setup},
        )
        body = {"scope": scope, "digest": digest, "setup": setup}
        started: Json = await self.post("/api/runs", body)
        return dict(started["run"])


class Studio(Session):
    """The shared, reading session, and new ones for proposals."""

    def __init__(self, app: Any, home: Path, access_key: str | None = None) -> None:
        super().__init__(app, access_key)
        self.app, self.home, self.access_key = app, home, access_key
        self.allowed = Allowed(home / "assistant" / "allowed_files.json")
        self.made: list[Path] = []  # folders with files that the assistant itself wrote
        self._products: dict[str, Json] = {}
        self._listing = asyncio.Lock()

    def session(self) -> Session:
        return Session(self.app, self.access_key)

    def run_folder(self, run_id: str) -> Path:
        return self.home / "runs" / run_id

    async def only_own(
        self, book: str, run_file: str | None = None, *, run: str = "", files: Iterable[str] = ()
    ) -> None:
        """Refuse files outside the book. `run_file` is one of the book, `run` is a run of it,
        and `files` are named in the chat: they may lie in the folder of any book."""
        books = await self.books()
        folders = [Path(held["folder"]) for held in books if held["id"] == book]
        chosen = self.run_folder(run) / "run.json" if run else None
        if run_file is not None and folders:
            chosen = folders[0] / run_file
        found: list[str] = []
        if chosen is not None and chosen.is_file():
            own = [*folders, chosen.parent, *self.made]
            found += await asyncio.to_thread(outside, chosen, own)
        near = [*(Path(held["folder"]) for held in books), *self.made]
        found += await asyncio.to_thread(strangers, files, near)
        if left := self.allowed.left(book, list(dict.fromkeys(found))):
            name = next((str(held["name"]) for held in books if held["id"] == book), book)
            raise NotOpen(book, name, left)

    async def table(self, book: str, run_file: str, name: str, limit: int) -> Json:
        """An input table of a book."""
        try:
            await self.only_own(book, run_file)
        except (api.AvkError, OSError) as error:
            raise StudioError(str(error)) from error
        path = f"/api/workspaces/{quote(book)}/table"
        return dict(await self.get(path, file=run_file, name=name, limit=limit))

    async def products(self) -> dict[str, Json]:
        async with self._listing:  # the first list takes seconds, so it is asked for once
            if not self._products:
                listed = await self.get("/api/catalog")
                self._products = {item["code"]: item for item in listed["products"]}
        return self._products

    async def books(self) -> list[Json]:
        return list((await self.get("/api/workspaces"))["workspaces"])

    async def run_files(self, book: str) -> list[Json]:
        return list((await self.get(f"/api/workspaces/{quote(book)}/runfiles"))["run_files"])

    async def runs(self) -> list[Json]:
        return list((await self.get("/api/runs"))["runs"])

    async def run(self, run_id: str) -> Json:
        return dict(await self.get(f"/api/runs/{quote(run_id)}"))

    async def finish_run(self, run_id: str, tell: Callable[[Json], Awaitable[None]]) -> Json:
        """Follow a run to its end, telling each new stage."""
        shown: tuple[Any, ...] = ()
        while True:
            meta = (await self.run(run_id))["run"]
            progress = None
            if meta["status"] not in FINISHED and meta.get("job"):
                job = await self.get(f"/api/jobs/{meta['job']}")
                progress = job.get("progress")
            now = (meta["status"], meta["stage"], progress)
            if now != shown:
                await tell(meta | {"progress": progress})
                shown = now
            if meta["status"] in FINISHED:
                return dict(meta)
            await asyncio.sleep(POLL_SECONDS)

    async def finish_job(self, job_id: str) -> Json:
        while True:
            job: Json = await self.get(f"/api/jobs/{job_id}")
            if job["status"] in FINISHED:
                return job
            await asyncio.sleep(POLL_SECONDS)
