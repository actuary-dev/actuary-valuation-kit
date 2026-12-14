"""The service and the graph on Postgres (plan sections 8.5 and 12; WP18).

The graph, governance, ledger and checkpointer are real; only the MCP servers are the invented
demo world, so no engine runs and nothing leaves the machine.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langgraph.types import Command

from avk_agents.agents.checkpoint import postgres_checkpointer, run_config
from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway
from avk_agents.agents.graph import build_graph
from avk_agents.agents.state import initial_state
from avk_agents.schemas.plan import Plan
from avk_agents.schemas.tools import Principal
from avk_agents.service.app import create_app
from avk_agents.service.wiring import StaticGateway
from avk_agents.storage.postgres import loop_factory
from tests.agents import support
from tests.service.test_app import ANALYST, decide_all, settings_for, settle

from .conftest import POSTGRES, Database

pytestmark = [POSTGRES, pytest.mark.integration]


def run(url: str, coroutine: Any) -> Any:
    return asyncio.run(coroutine, loop_factory=loop_factory(url))


def test_a_paused_thread_resumes_from_postgres_in_a_new_pool(
    database: Database, tmp_path: Path
) -> None:
    """Q1 pauses at its compute approval; the pool closes (the process ends). A new pool and
    a new graph read the typed state back and finish the thread, repeating no tool call."""
    gateway = WorldGateway(DemoWorld())
    rt = support.runtime(tmp_path, gateway)
    config = run_config("thread-postgres")

    async def first() -> list[Any]:
        async with postgres_checkpointer(database.url, schema=database.schema) as saver:
            graph = build_graph(saver)
            start = initial_state(support.Q1, thread_id="thread-postgres", user=support.REQUESTER)
            result: dict[str, Any] = await graph.ainvoke(start, config, context=rt)
            return list(result["__interrupt__"])

    (pause,) = run(database.url, first())
    assert pause.value["kind"] == "approve_compute"
    before = len(gateway.recorded)

    async def second() -> tuple[dict[str, Any], dict[str, Any]]:
        async with postgres_checkpointer(database.url, schema=database.schema) as saver:
            graph = build_graph(saver)
            snapshot = await graph.aget_state(config)
            reply = support.approve_everything(pause.value)
            result: dict[str, Any] = await graph.ainvoke(Command(resume=reply), config, context=rt)
            return dict(snapshot.values), result

    paused, result = run(database.url, second())
    assert isinstance(paused["plan"], Plan)
    assert result["status"] == "answered" and result["audit"].verdict == "pass"
    resumed = [c.tool for c in gateway.recorded[before:]]
    assert resumed.count("list_runs") == 0
    assert resumed.count("submit_aoc") == 1 and resumed.count("issue_approval") == 1
    assert not (tmp_path / "checkpoints.sqlite").exists()


def client_for(home: Path, url: str, principal: Principal | None = None) -> TestClient:
    settings = replace(settings_for(home), database_url=url)
    if principal is not None:
        settings = settings.with_principal(principal)
    app = create_app(settings, worker=False, tools=StaticGateway(WorldGateway(DemoWorld())))
    return TestClient(app, backend_options={"loop_factory": loop_factory(url)})


@pytest.fixture
def initialised(default_schema: Database) -> Iterator[Database]:
    from avk_agents.storage.bootstrap import init_database

    init_database(default_schema.url)
    yield default_schema


def test_a_demo_thread_runs_end_to_end_through_the_service(
    initialised: Database, tmp_path: Path
) -> None:
    from avk_agents.governance.ledger_postgres import PostgresLedger
    from avk_agents.storage.postgres import connect

    home = tmp_path / "home"
    with client_for(home, initialised.url) as client:
        wiring = client.app.state.wiring  # type: ignore[attr-defined]
        assert isinstance(wiring.ledger, PostgresLedger)
        started = client.post("/api/threads", json={"question": support.Q1}, headers=ANALYST)
        assert started.status_code == 200, started.text
        thread = started.json()["thread_id"]
        view = decide_all(client, thread, settle(client, thread))
        assert view["summary"]["status"] == "answered" and view["audit"]["verdict"] == "pass"
        answers = client.get("/api/answers").json()
        assert [a["answer_id"] for a in answers] == [view["answer"]["answer_id"]]
        events = client.get(f"/api/threads/{thread}/events").json()
        assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
        assert wiring.ledger.verify_chain()  # the released answer's chain verifies
    # Nothing of the three stores was written to the workspace's files.
    for name in ("ledger.duckdb", "checkpoints.sqlite", "jobs.sqlite"):
        assert not (home / name).exists(), name
    with connect(initialised.url, schema=initialised.schema) as owner:
        (row,) = owner.execute("SELECT record_id, products FROM answers").fetchall()
        checkpoints = owner.execute(
            "SELECT count(*) AS n FROM checkpoints WHERE thread_id = %s", [thread]
        ).fetchone()
    assert row["record_id"] == view["answer"]["answer_id"]
    assert row["products"] == ["UNIT_LINKED"]  # Q1 reads unit-linked evidence only
    assert checkpoints is not None and checkpoints["n"] > 0

    # Another replica on the same database: a caller entitled to TERM only sees no answer;
    # one entitled to unit-linked business sees it.
    term_only = Principal(user_id="demo-analyst", role="requester", products=("TERM",))
    with client_for(tmp_path / "replica", initialised.url, term_only) as replica:
        assert replica.get("/api/answers").json() == []
        assert replica.get(f"/api/answers/{row['record_id']}").status_code == 404
    unit_linked = term_only.model_copy(update={"products": ("UNIT_LINKED", "TERM")})
    with client_for(tmp_path / "replica", initialised.url, unit_linked) as replica:
        shown = replica.get(f"/api/answers/{row['record_id']}")
        assert shown.status_code == 200 and shown.json()["thread_id"] == thread
