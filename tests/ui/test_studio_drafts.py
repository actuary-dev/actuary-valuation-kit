"""Unsaved changes live in the studio home: private, tied to one browser session, deleted
after the idle limit, and kept over a restart."""

import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi import FastAPI  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from avk.ui.studio import drafts  # noqa: E402
from avk.ui.studio.drafts import Draft, DraftConflict, DraftStore, SessionEnded  # noqa: E402

pytestmark = pytest.mark.ui

EDITS = {"settings": {"Projection_Term": 20}, "scope": "selected", "selected": ["0001", "1"]}
AT = {"workspace": "term", "file": "valuation.json"}


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


def studio(home: Path, clock: Clock, key: str | None = None) -> TestClient:
    """One browser on one studio: a fresh client has no cookies."""
    app = FastAPI()
    store = DraftStore(home / "drafts", timedelta(hours=8), clock)

    @app.middleware("http")
    async def guard(request: Any, call_next: Any) -> Any:
        if not drafts.allowed(request, home, key):
            return JSONResponse({"detail": "locked"}, status_code=401)
        return await call_next(request)

    app.include_router(drafts.router(store, home, key))
    return TestClient(app)


def save(client: TestClient, revision: int = 0, **extra: Any) -> Any:
    return client.put("/api/draft", params=AT, json={"draft": EDITS, "revision": revision, **extra})


def test_a_draft_survives_a_reload_and_a_restart(tmp_path: Path, clock: Clock) -> None:
    first = studio(tmp_path, clock)
    assert first.get("/api/session").json()["state"] == "new"
    assert save(first).json()["revision"] == 1
    again = studio(tmp_path, clock)  # the studio restarted; the browser kept its cookie
    again.cookies = first.cookies
    session = again.get("/api/session").json()
    assert session["state"] == "active"
    assert [(d["workspace"], d["run_file"]) for d in session["drafts"]] == [
        ("term", "valuation.json")
    ]
    held = again.get("/api/draft", params=AT).json()
    assert held["revision"] == 1
    assert held["draft"]["selected"] == ["0001", "1"]
    assert held["draft"]["settings"] == {"Projection_Term": 20}


def test_another_browser_on_the_same_machine_sees_nothing(tmp_path: Path, clock: Clock) -> None:
    owner, visitor = studio(tmp_path, clock), studio(tmp_path, clock)
    owner.get("/api/session")
    save(owner)
    assert visitor.get("/api/draft", params=AT).status_code == 410
    session = visitor.get("/api/session").json()
    assert session["state"] == "new" and session["drafts"] == []
    assert visitor.get("/api/draft", params=AT).json()["draft"] is None


def test_an_idle_session_ends_and_its_files_are_deleted(tmp_path: Path, clock: Clock) -> None:
    client = studio(tmp_path, clock)
    opened = client.get("/api/session").json()["id"]
    save(client)
    clock.now += 7.9 * 3600
    # A page that only looks does not keep the session alive; a person working does.
    assert client.get("/api/session").json()["state"] == "active"
    client.post("/api/session/use")
    clock.now += 7.9 * 3600
    assert client.get("/api/draft", params=AT).json()["revision"] == 1
    clock.now += 8.1 * 3600
    late = save(client, 1)
    assert late.status_code == 410 and "8 hours" in late.json()["detail"]
    session = client.get("/api/session").json()
    assert session["state"] == "ended" and session["drafts"] == []
    assert session["id"] != opened
    assert "0001" not in "".join(
        p.read_text(encoding="utf-8") for p in (tmp_path / "drafts").rglob("*.json")
    )
    # The tab that stayed open cannot put the old edits into the session that replaced it.
    assert save(client, 0, session=opened).status_code == 410
    assert save(client, 0, session=session["id"]).status_code == 200


def test_expiry_does_not_wait_for_a_visit(tmp_path: Path, clock: Clock) -> None:
    store = DraftStore(tmp_path / "drafts", timedelta(minutes=30), clock)
    token = store.start()
    store.put(token, "term", "valuation.json", Draft(selected=["P1"]), 0)
    other = store.start()
    clock.now += 20 * 60
    store.use(other)
    clock.now += 20 * 60
    assert store.sweep() == 1
    assert store.active(other) and not store.active(token)
    with pytest.raises(SessionEnded):
        store.get(token, "term", "valuation.json")


def test_ending_the_session_removes_every_draft_now(tmp_path: Path, clock: Clock) -> None:
    client = studio(tmp_path, clock)
    client.get("/api/session")
    save(client)
    assert client.delete("/api/session").status_code == 200
    assert not list((tmp_path / "drafts").rglob("*.json"))
    assert client.get("/api/session").json()["state"] == "new"


def test_two_tabs_do_not_overwrite_each_other(tmp_path: Path, clock: Clock) -> None:
    store = DraftStore(tmp_path / "drafts", clock=clock)
    token = store.start()
    store.put(token, "term", "run.json", Draft(label="a"), 0)
    store.put(token, "term", "run.json", Draft(label="b"), 1)
    with pytest.raises(DraftConflict) as conflict:
        store.put(token, "term", "run.json", Draft(label="late"), 1)
    assert conflict.value.revision == 2
    held = store.get(token, "term", "run.json")
    assert held is not None and held.draft["label"] == "b"
    client = studio(tmp_path / "two", clock)
    client.get("/api/session")
    assert save(client).status_code == 200
    answer = save(client)
    assert answer.status_code == 409 and "another tab" in answer.json()["detail"]
    client.delete("/api/draft", params=AT)
    assert client.get("/api/draft", params=AT).json() | {"expires_at": ""} == {
        "draft": None,
        "revision": 0,
        "updated": None,
        "expires_at": "",
    }


def test_the_api_needs_the_key_from_the_link(tmp_path: Path, clock: Clock) -> None:
    key = drafts.access_key(tmp_path)
    assert drafts.access_key(tmp_path) == key  # a restart keeps open pages working
    stranger, owner = studio(tmp_path, clock, key), studio(tmp_path, clock, key)
    assert stranger.get("/api/session").status_code == 401
    assert stranger.post("/api/access", json={"key": "guess"}).status_code == 401
    assert stranger.get("/api/session").status_code == 401
    granted = owner.post("/api/access", json={"key": key})
    assert granted.status_code == 200
    cookie = granted.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "max-age" not in cookie
    assert owner.get("/api/session").status_code == 200


def test_only_the_pages_of_the_studio_are_answered(tmp_path: Path, clock: Clock) -> None:
    """A browser sends the cookie for pages on every port of this computer."""
    key = drafts.access_key(tmp_path)
    client = studio(tmp_path, clock, key)
    client.post("/api/access", json={"key": key})
    own = str(client.base_url)
    for foreign in (
        {"Referer": "http://127.0.0.1:9999/page"},
        {"Origin": "http://127.0.0.1:9999"},
        {"Sec-Fetch-Site": "same-site"},  # another port, with its address held back
        {"Sec-Fetch-Site": "cross-site"},
    ):
        assert client.get("/api/session", headers=foreign).status_code == 401, foreign
    for good in (
        {},  # the assistant and the start command are not browsers
        {"Referer": f"{own}/runs", "Sec-Fetch-Site": "same-origin"},
        {"Referer": f"{own}/console/", "Origin": own},
        {"Sec-Fetch-Site": "none"},  # typed into the address bar
    ):
        assert client.get("/api/session", headers=good).status_code == 200, good


def test_the_token_is_not_stored_and_the_folder_is_private(tmp_path: Path, clock: Clock) -> None:
    store = DraftStore(tmp_path / "drafts", clock=clock)
    token = store.start()
    store.put(token, "term", "run.json", Draft(), 0)
    names = [p.name for p in (tmp_path / "drafts").rglob("*")]
    texts = [p.read_text(encoding="utf-8") for p in (tmp_path / "drafts").rglob("*.json")]
    assert not any(token in text for text in (*names, *texts))
    if not store.private:
        pytest.skip("this file system has no permissions")
    if sys.platform != "win32":
        assert (tmp_path / "drafts").stat().st_mode & 0o077 == 0
        return
    listed = subprocess.run(
        ["icacls", str(tmp_path / "drafts")], capture_output=True, text=True, check=True
    ).stdout
    assert "Everyone" not in listed and "BUILTIN\\Users" not in listed


def test_the_studio_itself_guards_its_api_and_keeps_drafts(tmp_path: Path) -> None:
    from avk.ui.studio.server import create_app

    key = drafts.access_key(tmp_path)
    with TestClient(create_app(tmp_path, access_key=key)) as client:
        assert client.get("/api/workspaces").status_code == 401
        client.post("/api/access", json={"key": key})
        assert client.get("/api/workspaces").json() == {"workspaces": []}
        client.get("/api/session")
        assert save(client).json()["revision"] == 1
    with TestClient(create_app(tmp_path)) as embedded:  # no key: a test or embedding application
        assert embedded.get("/api/workspaces").status_code == 200
