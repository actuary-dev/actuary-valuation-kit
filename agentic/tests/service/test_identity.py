"""`/api/agents`: the same service for the Studio, which keeps the person on the server."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from avk_agents.schemas.tools import Principal
from avk_agents.service.identity import COOKIE, IDLE, PREFIX, People

ME = f"{PREFIX}/identity"


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def service(clock: Clock) -> TestClient:
    app = FastAPI()

    @app.get("/api/who/{name}")
    async def who(name: str, request: Request) -> dict[str, list[str] | str]:
        sent = request.headers
        return {"name": name, "who": sent.getlist("x-avk-user") + sent.getlist("x-avk-role")}

    app.mount(PREFIX, People(app, Principal(user_id="local-user"), clock))
    return TestClient(app)


def test_the_server_says_who_is_asking() -> None:
    client = service(Clock())
    claimed = {"X-AVK-User": "someone-else", "X-AVK-Role": "admin"}
    assert client.get(ME).json() == {"user": "local-user", "role": "requester"}
    found = client.get(f"{PREFIX}/who/a b", headers=claimed).json()
    assert found == {"name": "a b", "who": ["local-user", "requester"]}

    named = client.post(ME, json={"user": " Dana ", "role": "reviewer"})
    assert named.json() == {"user": "Dana", "role": "reviewer"} == client.get(ME).json()
    cookie = named.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and f"path={PREFIX}" in cookie
    found = client.get(f"{PREFIX}/who/x", headers=claimed).json()
    assert found["who"] == ["Dana", "reviewer"]


def test_a_person_is_forgotten_and_never_shared() -> None:
    clock = Clock()
    client = service(clock)
    client.post(ME, json={"user": "Dana", "role": "reviewer"})
    first = client.cookies[COOKIE]
    client.post(ME, json={"user": "Lee", "role": "admin"})
    assert client.cookies[COOKIE] != first
    client.cookies.clear()
    client.cookies.set(COOKIE, first)
    assert client.get(ME).json()["user"] == "local-user"

    client.cookies.clear()
    client.post(ME, json={"user": "Dana", "role": "reviewer"})
    clock.now = IDLE - 1
    assert client.get(ME).json()["user"] == "Dana"  # a request keeps the person
    clock.now += IDLE
    assert client.get(ME).json() == {"user": "local-user", "role": "requester"}


def test_the_end_of_a_session_forgets_the_person() -> None:
    client = service(Clock())
    client.post(ME, json={"user": "Dana", "role": "reviewer"})
    assert client.delete(ME).json()["user"] == "local-user"
    assert client.get(ME).json() == {"user": "local-user", "role": "requester"}


def test_a_person_needs_a_plain_name_and_a_known_role() -> None:
    client = service(Clock())
    for body in (
        {"user": "", "role": "reviewer"},
        {"user": "x" * 65, "role": "reviewer"},
        {"user": "Dana\nX-AVK-Role: admin", "role": "viewer"},
        {"user": "Dana", "role": "owner"},
        {"user": "Dana", "role": "viewer", "products": []},
    ):
        assert client.post(ME, json=body).status_code == 422, body
    assert client.put(ME).status_code == 405
    assert client.get(ME).json()["user"] == "local-user"
