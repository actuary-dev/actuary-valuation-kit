"""`/api/agents`: the address of the service for the pages of the Studio, and who uses it.

A page cannot say in a request who it acts for. A person names themselves once, at
`/api/agents/identity`, and the server acts for that person in every later request of the same
browser. So a question keeps the name that asked it, and nobody reviews their own answer. The
older addresses directly under `/api` read the development headers as before.
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from avk_agents.schemas.tools import Principal, Role

PREFIX = "/api/agents"
COOKIE = "avk_agents_person"
IDLE = 30 * 60.0  # seconds without a request, after which the browser is nobody in particular
HEADERS = (b"x-avk-user", b"x-avk-role")


class Person(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    user: str = Field(min_length=1, max_length=64, pattern=r"^[ -~]+$")
    role: Role


class People:
    """Serves `app`'s `/api/...` under `/api/agents/...`, as the person this browser named."""

    def __init__(
        self, app: ASGIApp, default: Principal, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.app, self.clock = app, clock
        self.default = Person(user=default.user_id, role=default.role)
        self.known: dict[str, tuple[Person, float]] = {}

    def person(self, token: str) -> Person:
        now = self.clock()
        self.known = {key: held for key, held in self.known.items() if now - held[1] < IDLE}
        found = self.known.get(token)
        if found is None:
            return self.default
        self.known[token] = (found[0], now)
        return found[0]

    async def identity(self, request: Request, token: str) -> JSONResponse:
        if request.method == "GET":
            return JSONResponse(self.person(token).model_dump())
        if request.method == "DELETE":  # the end of a session on a shared computer
            self.known.pop(token, None)
            return JSONResponse(self.default.model_dump())
        if request.method != "POST":
            return JSONResponse({"message": "Not allowed."}, status_code=405)
        try:
            person = Person.model_validate_json(await request.body())
        except ValidationError:
            message = "Give a name of up to 64 unaccented characters, and a role."
            return JSONResponse({"message": message}, status_code=422)
        self.known.pop(token, None)  # a new token, so an earlier one cannot act as this person
        token = secrets.token_urlsafe(32)
        self.known[token] = (person, self.clock())
        response = JSONResponse(person.model_dump())
        secure = request.url.scheme == "https"
        response.set_cookie(
            COOKIE, token, httponly=True, samesite="strict", secure=secure, path=PREFIX
        )
        return response

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope, receive)
        token = request.cookies.get(COOKIE, "")
        rest = scope["path"].partition(PREFIX)[2]
        if rest == "/identity":
            await (await self.identity(request, token))(scope, receive, send)
            return
        person = self.person(token)
        headers = [pair for pair in scope["headers"] if pair[0].lower() not in HEADERS]
        headers += zip(HEADERS, (person.user.encode(), person.role.encode()), strict=True)
        path = f"/api{rest}"
        inner = {**scope, "path": path, "raw_path": path.encode(), "root_path": ""}
        await self.app({**inner, "headers": headers}, receive, send)
