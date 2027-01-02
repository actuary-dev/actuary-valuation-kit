"""The service API over the invented demo world (interfaces.md section 7; plan 8.5 and 12).

The app runs the real graph, governance, ledger and SQLite checkpointer; only the MCP servers
are replaced by the fake world (`StaticGateway(WorldGateway(DemoWorld()))`), so no engine
runs and nothing leaves the machine.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway
from avk_agents.config import Settings
from avk_agents.schemas.tools import Principal
from avk_agents.service.app import create_app
from avk_agents.service.threads import ThreadStore
from avk_agents.service.wiring import StaticGateway
from tests.agents import support

pytestmark = pytest.mark.integration

ANALYST = {"X-AVK-User": "demo-analyst", "X-AVK-Role": "requester"}
OTHER = {"X-AVK-User": "someone-else", "X-AVK-Role": "requester"}
REVIEWER = {"X-AVK-User": "demo-reviewer", "X-AVK-Role": "reviewer"}
VIEWER = {"X-AVK-User": "auditor", "X-AVK-Role": "viewer"}


def settings_for(home: Path) -> Settings:
    base = Settings.from_env(home=home)
    principal = Principal(user_id="demo-analyst", role="requester")
    return Settings(
        home=base.home,
        repo_root=base.repo_root,
        principal=principal,
        model_provider="offline",
        models=base.models,
    )


def app_for(home: Path, world: DemoWorld, static: Path | None = None) -> Any:
    return create_app(
        settings_for(home),
        worker=False,
        static=static,
        tools=StaticGateway(WorldGateway(world)),
    )


@pytest.fixture
def world() -> DemoWorld:
    return DemoWorld()


@pytest.fixture
def client(tmp_path: Path, world: DemoWorld) -> Iterator[TestClient]:
    with TestClient(app_for(tmp_path / "home", world)) as test_client:
        yield test_client


def settle(client: TestClient, thread_id: str, timeout: float = 120.0) -> dict[str, Any]:
    """The thread view once the background step has stopped running."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        view: dict[str, Any] = client.get(f"/api/threads/{thread_id}").json()
        if view["summary"]["status"] != "running":
            return view
        time.sleep(0.05)
    raise AssertionError(f"thread {thread_id} is still running")


def decide_all(client: TestClient, thread_id: str, view: dict[str, Any]) -> dict[str, Any]:
    """Answer each card with its default, as the reviewer (requester for a clarify card)."""
    for _ in range(12):
        if view["summary"]["status"] != "awaiting_human":
            return view
        card = view["pending"][0]
        decision = support.approve_everything(card)
        value = decision.get("value", {})
        body = {
            "interrupt_id": card["interrupt_id"],
            "decision": decision["decision"],
            "value": {"choice": value} if isinstance(value, str) else value,
        }
        headers = ANALYST if card["kind"] == "clarify_scope" else REVIEWER
        response = client.post(f"/api/threads/{thread_id}/resume", json=body, headers=headers)
        assert response.status_code == 200, response.text
        view = settle(client, thread_id)
    return view


def test_a_question_runs_in_the_background_and_streams_its_events(client: TestClient) -> None:
    started = client.post("/api/threads", json={"question": support.Q2}, headers=ANALYST)
    assert started.status_code == 200, started.text
    summary = started.json()
    assert summary["status"] == "running" and summary["user_id"] == "demo-analyst"
    view = decide_all(client, summary["thread_id"], settle(client, summary["thread_id"]))

    assert view["summary"]["status"] == "answered"
    assert view["audit"]["verdict"] == "pass"
    assert view["answer"]["thread_id"] == summary["thread_id"]
    assert view["plan"]["tasks"] and view["findings"] and view["evidence"]

    events = client.get(f"/api/threads/{summary['thread_id']}/events").json()
    seqs = [event["seq"] for event in events]
    assert seqs == sorted(set(seqs)) and seqs[0] == 1  # strictly increasing, from 1
    assert events[-1]["kind"] == "status" and events[-1]["payload"]["status"] == "answered"
    later = client.get(f"/api/threads/{summary['thread_id']}/events?after={seqs[-3]}").json()
    assert [event["seq"] for event in later] == seqs[-2:]

    # The stream replays from its cursor and ends with the finished thread.
    with client.stream(
        "GET",
        f"/api/threads/{summary['thread_id']}/events?after={seqs[-2]}",
        headers={**ANALYST, "Accept": "text/event-stream"},
    ) as stream:
        assert stream.headers["content-type"].startswith("text/event-stream")
        frames = [line for line in stream.iter_lines() if line.startswith("data:")]
    assert [json.loads(frame[5:])["seq"] for frame in frames] == seqs[-1:]

    answers = client.get("/api/answers").json()
    assert [a["answer_id"] for a in answers] == [view["answer"]["answer_id"]]
    assert client.get(f"/api/answers/{answers[0]['answer_id']}").json() == answers[0]
    item = view["evidence"][0]
    detail = client.get(
        f"/api/evidence/{item['evidence_id']}",
        params={"thread_id": summary["thread_id"]},
        headers=ANALYST,
    ).json()
    assert detail["item"]["evidence_id"] == item["evidence_id"]
    assert detail["appendix"]["run_ids"] == item["provenance"]["run_ids"]


def test_approval_cards_check_the_decider(client: TestClient) -> None:
    thread_id = client.post("/api/threads", json={"question": support.Q1}, headers=ANALYST).json()[
        "thread_id"
    ]
    view = settle(client, thread_id)
    assert view["summary"]["status"] == "awaiting_human"
    (card,) = view["pending"]
    inbox = client.get("/api/interrupts").json()
    assert [c["interrupt_id"] for c in inbox] == [card["interrupt_id"]]

    body = {"interrupt_id": card["interrupt_id"], "decision": "approve"}
    if card["kind"] == "approve_compute":
        # Another requester may not decide the analyst's card; a viewer decides nothing.
        assert (
            client.post(f"/api/threads/{thread_id}/resume", json=body, headers=OTHER).status_code
            == 403
        )
        assert (
            client.post(f"/api/threads/{thread_id}/resume", json=body, headers=VIEWER).status_code
            == 403
        )
    wrong = {"interrupt_id": card["interrupt_id"], "decision": "release"}
    if "release" not in card["allowed_decisions"]:
        assert (
            client.post(
                f"/api/threads/{thread_id}/resume", json=wrong, headers=REVIEWER
            ).status_code
            == 422
        )
    stale = {"interrupt_id": "int_000000000000", "decision": "approve"}
    assert (
        client.post(f"/api/threads/{thread_id}/resume", json=stale, headers=REVIEWER).status_code
        == 409
    )
    # A new question on a thread waiting for a decision is refused.
    again = {"question": support.Q1, "thread_id": thread_id}
    assert client.post("/api/threads", json=again, headers=ANALYST).status_code == 409

    view = decide_all(client, thread_id, view)
    assert view["summary"]["status"] == "answered", view["summary"]
    approvals = {(a["interrupt"], a["decided_by"]) for a in view["approvals"]}
    assert ("approve_compute", "demo-reviewer") in approvals
    assert view["jobs"] and all(job["state"] == "completed" for job in view["jobs"])
    assert client.get("/api/interrupts").json() == []


def test_refusals_and_unknown_threads(client: TestClient) -> None:
    assert (
        client.post("/api/threads", json={"question": support.Q2}, headers=VIEWER).status_code
        == 403
    )
    assert client.post("/api/threads", json={"question": "?"}, headers=ANALYST).status_code == 422
    assert client.get("/api/threads/thr_missing").status_code == 404
    assert client.get("/api/threads/thr_missing/events").status_code == 404
    response = client.get("/api/evidence/ev_000000000000", params={"thread_id": "thr_missing"})
    assert response.status_code == 404


def test_a_thread_survives_a_restart(tmp_path: Path, world: DemoWorld) -> None:
    """The checkpoint holds a waiting thread across a restart, and a thread the old process
    left `running` resumes from its last checkpoint when the new one starts."""
    home = tmp_path / "home"
    with TestClient(app_for(home, world)) as first:
        thread_id = first.post(
            "/api/threads", json={"question": support.Q1}, headers=ANALYST
        ).json()["thread_id"]
        waiting = settle(first, thread_id)
        assert waiting["summary"]["status"] == "awaiting_human"
        last_seq = first.get(f"/api/threads/{thread_id}/events").json()[-1]["seq"]

    # As if the process died mid-step: the summary still says running.
    store = ThreadStore(settings_for(home).home / "threads.sqlite")
    record = store.get(thread_id)
    assert record is not None
    store.put(record.model_copy(update={"status": "running"}))
    store.close()

    with TestClient(app_for(home, world)) as second:
        view = settle(second, thread_id)
        assert view["summary"]["status"] == "awaiting_human"
        assert [c["interrupt_id"] for c in view["pending"]] == [
            c["interrupt_id"] for c in waiting["pending"]
        ]
        events = second.get(f"/api/threads/{thread_id}/events?after={last_seq}").json()
        assert events and events[0]["seq"] == last_seq + 1  # the sequence continues
        view = decide_all(second, thread_id, view)
        assert view["summary"]["status"] == "answered"


def test_data_endpoints_and_the_frontend(tmp_path: Path, world: DemoWorld) -> None:
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text(
        "<!doctype html><html lang=en><title>AVK</title>", encoding="utf-8"
    )
    (static / "assets" / "app.js").write_text("export {};", encoding="utf-8")
    with TestClient(app_for(tmp_path / "home", world, static)) as client:
        info = client.get("/api/info", headers=REVIEWER).json()
        assert info["model_provider"] == "offline" and info["user"]["role"] == "reviewer"
        assert {s["name"] for s in info["servers"]} == {
            "actuarial-data",
            "valuation-engine",
            "methodology-docs",
        }
        runs = client.get("/api/runs", params={"product": "UNIT_LINKED"}).json()
        assert runs and all("UNIT_LINKED" in r["products"] for r in runs)
        run_id = runs[0]["run_id"]
        # The fake world has no describe_run: the tool error passes through with its code.
        described = client.get(f"/api/runs/{run_id}")
        assert described.status_code == 404 and described.json()["code"] == "not_found"
        measure = client.get(f"/api/runs/{run_id}/measures/ul.total_reserve")
        assert measure.status_code == 200, measure.text
        missing = client.get("/api/runs/run_0000000000000000")
        assert missing.status_code == 404 and missing.json()["error"] is True
        assert client.get("/api/capabilities").json()["products"]
        assert client.get("/").text.startswith("<!doctype html>")
        assert client.get("/answers").text.startswith("<!doctype html>")  # client routes
        assert client.get("/assets/app.js").text == "export {};"
        assert client.get("/api/nothing").status_code == 404


def test_openapi_document_is_current_and_lists_every_endpoint() -> None:
    """docs/openapi.json is what scripts/export_openapi.py writes, with interfaces.md 7's paths."""
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "scripts" / "export_openapi.py"
    spec = importlib.util.spec_from_file_location("export_openapi", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["--check"]) == 0
    paths = set(json.loads(module.DEFAULT.read_text(encoding="utf-8"))["paths"])
    assert paths == {
        "/api/info",
        "/api/tuning",
        "/api/experiments",
        "/api/experiments/{id}",
        "/api/threads",
        "/api/threads/{thread_id}",
        "/api/threads/{thread_id}/events",
        "/api/threads/{thread_id}/resume",
        "/api/interrupts",
        "/api/answers",
        "/api/answers/{answer_id}",
        "/api/reviews",
        "/api/reviews/queue",
        "/api/online/scores",
        "/api/online/queue",
        "/api/evidence/{evidence_id}",
        "/api/runs",
        "/api/studio-runs",
        "/api/runs/{run_id}",
        "/api/runs/{run_id}/measures/{measure}",
        "/api/runs/{run_id}/rollforward",
        "/api/compare",
        "/api/measures",
        "/api/views/bases",
        "/api/views/ladders",
        "/api/views/movement",
        "/api/capabilities",
        "/api/decisions/{decision_id}",
        "/api/decisions/{decision_id}/revoke",
        "/api/jobs",
        "/api/docs/search",
    }
