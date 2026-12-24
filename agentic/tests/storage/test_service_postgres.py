"""The service and the graph on Postgres (plan sections 8.5 and 12; WP18).

The graph, governance, ledger and checkpointer are real; only the MCP servers are the invented
demo world, so no engine runs and nothing leaves the machine.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langgraph.types import Command

from avk_agents.agents.checkpoint import postgres_checkpointer, run_config
from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway
from avk_agents.agents.graph import build_graph
from avk_agents.agents.state import initial_state
from avk_agents.governance.reviews import workspace_records
from avk_agents.jobs.approvals import sign, verify
from avk_agents.schemas.plan import Plan
from avk_agents.schemas.tools import Principal
from avk_agents.service.app import create_app
from avk_agents.service.wiring import StaticGateway
from avk_agents.storage.postgres import loop_factory
from tests.agents import support
from tests.service.test_app import ANALYST, REVIEWER, app_for, decide_all, settings_for, settle
from tests.service.test_reviews import answered, body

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


def client_for(
    home: Path,
    url: str,
    key: Path,
    principal: Principal | None = None,
    gateway: WorldGateway | None = None,
    *,
    review_sample_rate: float | None = None,
) -> TestClient:
    settings = replace(
        settings_for(home), database_url=url, signing_key_file=key, replica_id=home.name
    )
    if principal is not None:
        settings = settings.with_principal(principal)
    if review_sample_rate is not None:
        settings = replace(settings, online_review_sample_rate=review_sample_rate)
    app = create_app(
        settings, worker=False, tools=StaticGateway(gateway or WorldGateway(DemoWorld()))
    )
    return TestClient(app, backend_options={"loop_factory": loop_factory(url)})


@pytest.fixture
def initialised(default_schema: Database) -> Iterator[Database]:
    from avk_agents.storage.bootstrap import init_database

    init_database(default_schema.url)
    yield default_schema


@pytest.fixture
def key(tmp_path: Path) -> Path:
    path = tmp_path / "shared-approval.key"
    path.write_bytes(bytes(range(32)))
    return path


def test_a_demo_thread_runs_end_to_end_through_the_service(
    initialised: Database, tmp_path: Path, key: Path
) -> None:
    from avk_agents.governance.ledger_postgres import PostgresLedger
    from avk_agents.storage.postgres import connect

    home = tmp_path / "home"
    with client_for(home, initialised.url, key) as client:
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
    for name in ("ledger.duckdb", "checkpoints.sqlite", "jobs.sqlite", "threads.sqlite"):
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
    with client_for(tmp_path / "replica", initialised.url, key, term_only) as replica:
        assert replica.get("/api/answers").json() == []
        assert replica.get(f"/api/answers/{row['record_id']}").status_code == 404
        assert replica.get("/api/threads").json() == []
        assert replica.get(f"/api/threads/{thread}").status_code == 404
        assert replica.get(f"/api/threads/{thread}/events").status_code == 404
    unit_linked = term_only.model_copy(update={"products": ("UNIT_LINKED", "TERM")})
    with client_for(tmp_path / "replica", initialised.url, key, unit_linked) as replica:
        shown = replica.get(f"/api/answers/{row['record_id']}")
        assert shown.status_code == 200 and shown.json()["thread_id"] == thread
        assert [r["thread_id"] for r in replica.get("/api/threads").json()] == [thread]


class HeldWorldGateway(WorldGateway):
    """Pause the first tool call so the other replica can attach a live SSE reader."""

    def __init__(self, world: DemoWorld) -> None:
        super().__init__(world)
        self.entered = Event()
        self.proceed = Event()

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any:
        if not self.entered.is_set():
            self.entered.set()
            assert await asyncio.to_thread(self.proceed.wait, 20)
        return await super().call(server, tool, arguments)


def stream_events(client: TestClient, thread_id: str, after: int = 0) -> list[dict[str, Any]]:
    with client.stream(
        "GET",
        f"/api/threads/{thread_id}/events",
        params={"after": after},
        headers={"Accept": "text/event-stream"},
    ) as response:
        assert response.status_code == 200
        return [json.loads(line[5:]) for line in response.iter_lines() if line.startswith("data:")]


@pytest.mark.parametrize("notifications", [True, False], ids=["listening", "missed-notices"])
def test_two_live_replicas_share_threads_streams_approvals_and_reviews(
    initialised: Database, tmp_path: Path, key: Path, notifications: bool
) -> None:
    world = DemoWorld()
    gate = HeldWorldGateway(world)
    with (
        client_for(tmp_path / "replica-a", initialised.url, key, gateway=gate) as a,
        client_for(
            tmp_path / "replica-b",
            initialised.url,
            key,
            gateway=WorldGateway(world),
            review_sample_rate=1.0,
        ) as b,
    ):
        started = a.post("/api/threads", json={"question": support.Q1}, headers=ANALYST)
        assert started.status_code == 200, started.text
        thread = started.json()["thread_id"]
        assert gate.entered.wait(10)
        manager_b = b.app.state.threads  # type: ignore[attr-defined]
        manager_a = a.app.state.threads  # type: ignore[attr-defined]
        assert manager_a.replica != manager_b.replica
        assert b.get("/api/threads").json() == [started.json()]
        assert manager_b._notices.connected.is_set()
        if not notifications:
            assert b.portal is not None
            b.portal.call(manager_b._notices.close)

        with ThreadPoolExecutor(max_workers=1) as pool:
            remote = pool.submit(stream_events, b, thread)
            try:
                assert b.portal is not None
                deadline = time.monotonic() + 10
                while not b.portal.call(lambda: thread in manager_b._notices._watchers):
                    assert time.monotonic() < deadline
                    time.sleep(0.02)
                assert not remote.done()  # this client is listening while A is still running
            finally:
                gate.proceed.set()
            first_frames = remote.result(timeout=30)
        assert first_frames[-1]["payload"]["status"] == "awaiting_human"
        pending = settle(b, thread)
        assert pending["pending"][0]["kind"] == "approve_compute"
        assert manager_a.store.lease(thread) is None
        view = decide_all(b, thread, pending)
        assert view["summary"]["status"] == "answered" and view["audit"]["verdict"] == "pass"
        assert not any(c.tool == "issue_approval" for c in gate.recorded)

        second_frames = stream_events(b, thread, after=first_frames[-1]["seq"])
        combined = first_frames + second_frames
        assert [frame["seq"] for frame in combined] == list(range(1, len(combined) + 1))
        assert combined == a.get(f"/api/threads/{thread}/events").json()
        assert second_frames[-1]["payload"]["status"] == "answered"

        item = a.get("/api/reviews/queue").json()["items"][0]
        deadline = time.monotonic() + 10
        while not (online := a.get("/api/online/queue", headers=REVIEWER).json())["waiting"]:
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert online["waiting"] == 1 and online["items"][0]["answer_id"] == item["answer_id"]
        assert "sampled_for_review" in online["items"][0]["reasons"]
        signed = a.post("/api/reviews", json=body(item), headers=REVIEWER)
        assert signed.status_code == 201, signed.text
        assert b.get("/api/reviews", params={"answer_id": item["answer_id"]}).json() == [
            signed.json()
        ]
        assert b.get("/api/reviews/queue").json()["signed_off"] == 1

        now = datetime(2026, 12, 1, tzinfo=UTC)
        token = sign(
            manager_a.wiring.settings,
            spec_sha256="a" * 64,
            user_id="demo-analyst",
            role="reviewer",
            expires_at=now + timedelta(minutes=1),
        )
        assert verify(
            manager_b.wiring.settings,
            token,
            spec_sha256="a" * 64,
            user_id="demo-analyst",
            required="reviewer",
            now=now,
        ) == (True, "approved")

        follow_up = b.post(
            "/api/threads", headers=ANALYST, json={"thread_id": thread, "question": support.Q2}
        )
        assert follow_up.status_code == 200, follow_up.text
        finished = decide_all(a, thread, settle(a, thread))
        # The invented world also returns insufficient evidence for Q2 after Q1 on SQLite.
        assert finished["summary"]["status"] == "insufficient_evidence"
        assert finished["summary"]["question"] == support.Q2
        turn = stream_events(a, thread, after=combined[-1]["seq"])
        assert turn[0]["payload"]["turn"] == 2
        assert turn[-1]["payload"]["status"] == "insufficient_evidence"
        assert [frame["seq"] for frame in turn] == list(
            range(combined[-1]["seq"] + 1, combined[-1]["seq"] + len(turn) + 1)
        )


def test_a_new_runner_recovers_an_accepted_decision_after_expiry(
    initialised: Database, tmp_path: Path, key: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from avk_agents.storage.postgres import connect

    world = DemoWorld()
    survivor = WorldGateway(world)
    with (
        client_for(tmp_path / "crashed", initialised.url, key, gateway=WorldGateway(world)) as a,
        client_for(tmp_path / "survivor", initialised.url, key, gateway=survivor) as b,
    ):
        started = a.post("/api/threads", json={"question": support.Q1}, headers=ANALYST)
        assert started.status_code == 200, started.text
        thread = started.json()["thread_id"]
        card = settle(a, thread)["pending"][0]
        assert card["kind"] == "approve_compute"
        # The service acknowledged the decision, then crashed before LangGraph received it.
        manager_a = a.app.state.threads  # type: ignore[attr-defined]
        monkeypatch.setattr(manager_a, "_launch", lambda *args, **kwargs: None)
        accepted = a.post(
            f"/api/threads/{thread}/resume",
            headers=REVIEWER,
            json={"interrupt_id": card["interrupt_id"], "decision": "approve"},
        )
        assert accepted.status_code == 200, accepted.text
        manager_b = b.app.state.threads  # type: ignore[attr-defined]
        assert b.portal is not None
        b.portal.call(manager_b._claim)
        assert not survivor.recorded  # the lease is still live
        with connect(initialised.url, schema=initialised.schema) as db:
            db.execute(
                "UPDATE thread_leases SET expires_at = clock_timestamp() WHERE thread_id = %s",
                [thread],
            )
        b.portal.call(manager_b._claim)
        view = decide_all(b, thread, settle(b, thread))
        assert view["summary"]["status"] == "answered" and view["audit"]["verdict"] == "pass"
        assert sum(call.tool == "issue_approval" for call in survivor.recorded) == 1


def test_db_copy_moves_a_demo_thread_and_review(
    initialised: Database, tmp_path: Path, key: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from avk_agents.service.cli import main

    home = tmp_path / "file-workspace"
    with TestClient(app_for(home, DemoWorld())) as local:
        answer = answered(local, support.Q1)
        item = local.get("/api/reviews/queue").json()["items"][0]
        review = local.post("/api/reviews", headers=REVIEWER, json=body(item))
        assert review.status_code == 201, review.text
        summaries = local.get("/api/threads").json()
        events = local.get(f"/api/threads/{answer['thread_id']}/events").json()

    args = ["db", "copy", "--from-home", str(home)]
    capsys.readouterr()
    assert main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["threads"]["copied"] == report["reviews"]["copied"] == 1
    assert (
        report["threads_identical"] and report["reviews_identical"] and report["reviews_verified"]
    )
    assert report["unfinished_threads"] == []
    assert main(args) == 0
    repeat = json.loads(capsys.readouterr().out)
    assert repeat["threads"]["already_present"] == repeat["reviews"]["already_present"] == 1
    assert repeat["threads"]["copied"] == repeat["reviews"]["copied"] == 0
    with client_for(tmp_path / "target", initialised.url, key) as target:
        assert target.get("/api/threads").json() == summaries
        assert target.get(f"/api/threads/{answer['thread_id']}").json()["answer"] == answer
        assert target.get(f"/api/threads/{answer['thread_id']}/events").json() == events
        assert target.get("/api/reviews").json() == [review.json()]
        settings = target.app.state.wiring.settings  # type: ignore[attr-defined]
        (exported,), (released,) = workspace_records(settings)
        assert exported.model_dump(mode="json") == review.json()
        assert released.answer_id == answer["answer_id"]
