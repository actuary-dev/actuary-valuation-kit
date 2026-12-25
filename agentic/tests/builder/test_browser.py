"""The whole way in a real browser, with both models scripted and the engine itself."""

import os
import shutil
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import uvicorn
from avk.ui.studio import drafts
from fastapi import FastAPI

from avk_agents.assistant.site import create_site

from ..conftest import REPOSITORY
from .test_chat import BRIEF, Chat, providers
from .test_whole_route import EXAMPLE, wrong_then_right

pytestmark = pytest.mark.engine
# Where Playwright is installed: `npm ci` in agentic/web, or another folder that has it.
WEB = Path(os.environ.get("PLAYWRIGHT_FROM", REPOSITORY / "agentic" / "web"))


@pytest.fixture
def link(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """The running app, opened as a person does: with the key in the link."""
    monkeypatch.setenv("AVK_EXTENSIONS_FILE", str(tmp_path / "enabled.json"))
    monkeypatch.delenv("AVK_BUILDER", raising=False)
    home = tmp_path / "home"
    chat = Chat(
        ("propose_product", {"brief": BRIEF}),
        ("propose_run", {"product": "TERM"}),
        ("compare_products", {"product": "DECREASING_TERM", "other": "TERM"}),
        "The falling cover costs less.",
    )
    model = wrong_then_right()
    site = create_site(
        home,
        FastAPI(),
        access_key=drafts.access_key(home),
        providers=providers(tmp_path, chosen=True),
        model=lambda _: chat,
        builder=lambda: model,
    )
    server = uvicorn.Server(uvicorn.Config(site, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(600):
        if server.started:
            break
        time.sleep(0.1)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}/#key={drafts.access_key(home)}"
    server.should_exit = True
    thread.join(30)


def test_a_person_asks_for_a_product_and_uses_it(link: str, tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None or not (WEB / "node_modules" / "@playwright" / "test").is_dir():
        pytest.skip("needs Node and Playwright: run `npm ci` in agentic/web")
    script = Path(__file__).with_name("ask_build_use.mjs")
    done = subprocess.run(
        [node, str(script), link, str(WEB)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=2400,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-4000:]
    with httpx.Client(base_url=link.split("/#")[0], timeout=60) as http:
        http.post("/api/access", json={"key": link.split("#key=")[1]}).raise_for_status()
        runs = http.get("/api/runs").json()["runs"]
        assert [run["status"] for run in runs] == ["completed", "completed"]
        # The newest first: the chat valued the starting product, the home page the new one.
        term, falling = (http.get(f"/api/runs/{run['id']}").json()["headline"] for run in runs)
    assert [line["product"] for line in (*term, *falling)] == ["TERM", "DECREASING_TERM"]
    assert term[0]["values"].keys() == falling[0]["values"].keys()
    assert term[0]["values"] != falling[0]["values"]
    assert (tmp_path / "home" / "books" / EXAMPLE.name / "valuation.json").is_file()
