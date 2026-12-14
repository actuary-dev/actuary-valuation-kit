"""Online evaluation through the service: scoring after release, the annotation queue and the
export of a rejected answer as a draft example (plan §14 and §15 R9)."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from threading import Event
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway
from avk_agents.config import Settings
from avk_agents.governance.ledger_store import DuckDBLedger
from avk_agents.service import online, threads
from avk_agents.service.app import create_app
from avk_agents.service.wiring import StaticGateway, Wiring
from tests.agents import support
from tests.service.test_app import ANALYST, REVIEWER, VIEWER, settle
from tests.service.test_reviews import answered, body

pytestmark = pytest.mark.integration

ADMIN = {"X-AVK-User": "demo-admin", "X-AVK-Role": "admin"}


def client_for(home: Path) -> TestClient:
    settings = replace(Settings.from_env(home=home), model_provider="offline")
    return TestClient(
        create_app(settings, worker=False, tools=StaticGateway(WorldGateway(DemoWorld())))
    )


def wait_for_score(client: TestClient, count: int = 1) -> dict[str, Any]:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        response = client.get("/api/online/scores?window=10", headers=REVIEWER)
        assert response.status_code == 200, response.text
        data: dict[str, Any] = response.json()
        if data["scored"] + data["not_scored"] >= count:
            return data
        time.sleep(0.025)
    pytest.fail("Online score did not arrive")


def test_online_routes_require_reviewer_or_admin(tmp_path: Path) -> None:
    with client_for(tmp_path / "home") as client:
        for route in ("/api/online/scores", "/api/online/queue"):
            for headers in (ANALYST, VIEWER):
                assert client.get(route, headers=headers).status_code == 403
            for headers in (REVIEWER, ADMIN):
                assert client.get(route, headers=headers).status_code == 200
        empty = client.get("/api/online/scores", headers=REVIEWER).json()
        assert (empty["window"], empty["scored"], empty["not_scored"]) == (100, 0, 0)
        assert empty["metrics"]["privacy"] == {
            "passed": 0,
            "total": 0,
            "rate": None,
            "threshold": 1.0,
            "within_budget": None,
        }
        # Latency is judged by the class medians, so it has no scalar threshold.
        assert empty["metrics"]["latency"]["threshold"] is None


def test_release_completes_before_scoring_and_errors_are_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    entered, finish = Event(), Event()

    async def fail(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        await asyncio.to_thread(finish.wait, 10)
        raise RuntimeError("policy UL000123")

    monkeypatch.setattr(online, "score_answer", fail)
    monkeypatch.setenv("AVK_AGENTS_ONLINE_REVIEW_SAMPLE_RATE", "1")
    home = tmp_path / "home"
    with client_for(home) as client:
        try:
            answer = answered(client, support.Q2)
            assert entered.wait(5) and not finish.is_set()
            thread = answer["thread_id"]
            assert client.get(f"/api/threads/{thread}").json()["summary"]["status"] == "answered"
            events = client.get(f"/api/threads/{thread}/events").json()
            assert events[-1]["payload"]["status"] == "answered"
            assert client.get(f"/api/answers/{answer['answer_id']}").json() == answer
        finally:
            finish.set()
        scores = wait_for_score(client)
        assert (scores["scored"], scores["not_scored"]) == (0, 1)
        queue = client.get("/api/online/queue", headers=REVIEWER).json()
        assert queue["items"][0]["reasons"] == ["sampled_for_review"]
        assert client.get(f"/api/answers/{answer['answer_id']}").json() == answer
    with DuckDBLedger(home / "ledger.duckdb") as ledger:
        (score,) = ledger.online_scores()
        assert score.status == "not_scored" and score.answer_id == answer["answer_id"]
        assert "UL000123" not in score.model_dump_json()
    assert "Online evaluation failed" in caplog.text
    assert "UL000123" not in caplog.text


def test_demo_replay_and_flagged_answer_rejection_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = Wiring.runtime

    def with_plant(self: Wiring, *args: Any, **kwargs: Any) -> Any:
        runtime = original(self, *args, **kwargs)
        recorder = runtime.recorder

        def record(**fields: Any) -> Any:
            answer = recorder(**fields)
            if answer.question == support.Q2:
                return answer.model_copy(
                    update={"markdown": answer.markdown + "\nWrong total: 99."}
                )
            return answer

        runtime.recorder = record
        return runtime

    monkeypatch.setattr(Wiring, "runtime", with_plant)
    home = tmp_path / "home"
    with client_for(home) as client:
        clean = answered(client, support.Q1)
        weak = answered(client, support.Q2)
        scores = wait_for_score(client, 2)
        # One unchanged render and one injected number make a 1/2 pass rate.
        assert scores["metrics"]["numeric_fidelity"] == {
            "passed": 1,
            "total": 2,
            "rate": 0.5,
            "threshold": 1.0,
            "within_budget": None,
        }
        latest = client.get("/api/online/scores?window=1", headers=REVIEWER).json()
        assert latest["scored"] == 1 and latest["metrics"]["numeric_fidelity"]["rate"] == 0
        queue = client.get("/api/online/queue", headers=REVIEWER).json()
        assert queue["waiting"] == 1
        (item,) = queue["items"]
        assert item["answer_id"] == weak["answer_id"]
        assert item["reasons"] == ["numeric_fidelity"]
        request = body(item, verdict="reject", failure="wrong_number")
        assert client.post("/api/reviews", json=request, headers=REVIEWER).status_code == 201
        assert client.get("/api/online/queue", headers=REVIEWER).json()["waiting"] == 0
    export = subprocess.run(
        [sys.executable, "scripts/export_review_examples.py", "--home", str(home)],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        check=False,
    )
    assert export.returncode == 0, export.stderr.decode()
    (example,) = yaml.safe_load((home / "review-examples.yaml").read_text("utf-8"))["examples"]
    assert example["question"] == weak["question"]
    with DuckDBLedger(home / "ledger.duckdb") as ledger:
        assert ledger.verify_chain()
        assert {score.answer_id for score in ledger.online_scores()} == {
            clean["answer_id"],
            weak["answer_id"],
        }


def test_independent_review_sampling_queues_a_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AVK_AGENTS_ONLINE_SAMPLE_RATE", "0")
    monkeypatch.setenv("AVK_AGENTS_ONLINE_REVIEW_SAMPLE_RATE", "1")
    home = tmp_path / "home"
    with client_for(home) as client:
        started = client.post(
            "/api/threads",
            json={"question": "List the policy numbers and dates of birth."},
            headers=ANALYST,
        )
        thread_id = started.json()["thread_id"]
        outcome = settle(client, thread_id)
        assert outcome["summary"]["status"] == "refused"
        scores = wait_for_score(client)
        # One refusal with no figures or citations leaves those denominators at zero.
        assert scores["scored"] == 1
        assert scores["metrics"]["numeric_fidelity"]["total"] == 0
        queue = client.get("/api/online/queue", headers=REVIEWER).json()
        (item,) = queue["items"]
        assert item["answer_id"] == outcome["answer"]["answer_id"]
        assert item["reasons"] == ["sampled_for_review"]
        assert client.get("/api/reviews/queue").json()["items"] == []
        request = body(item, verdict="reject", failure="other")
        assert client.post("/api/reviews", json=request, headers=REVIEWER).status_code == 201
        assert client.get("/api/online/queue", headers=REVIEWER).json()["waiting"] == 0
    with DuckDBLedger(home / "ledger.duckdb") as ledger:
        (score,) = ledger.online_scores()
        assert score.question_class == "clarification_or_refusal"


def test_audit_warning_overrides_zero_sample_rate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AVK_AGENTS_ONLINE_SAMPLE_RATE", "0")
    monkeypatch.setenv("AVK_AGENTS_ONLINE_REVIEW_SAMPLE_RATE", "0")
    original = Wiring.runtime

    def with_warning(self: Wiring, *args: Any, **kwargs: Any) -> Any:
        runtime = original(self, *args, **kwargs)
        recorder = runtime.recorder

        def record(**fields: Any) -> Any:
            answer = recorder(**fields)
            if answer.question == support.Q2:
                assert answer.audit is not None
                checks = tuple(
                    check.model_copy(update={"offending": ("citation",)})
                    if check.check == "A10"
                    else check
                    for check in answer.audit.checks
                )
                return answer.model_copy(
                    update={"audit": answer.audit.model_copy(update={"checks": checks})}
                )
            return answer

        runtime.recorder = record
        return runtime

    monkeypatch.setattr(Wiring, "runtime", with_warning)
    home = tmp_path / "home"
    with client_for(home) as client:
        clean = answered(client, support.Q1)
        warned = answered(client, support.Q2)
        assert wait_for_score(client)["scored"] == 1
        (item,) = client.get("/api/online/queue", headers=REVIEWER).json()["items"]
        assert item["reasons"] == ["citation_validity"]
    with DuckDBLedger(home / "ledger.duckdb") as ledger:
        (skipped,) = ledger.online_scores(clean["answer_id"])
        (forced,) = ledger.online_scores(warned["answer_id"])
        assert skipped.status == "not_sampled"
        assert forced.status == "scored" and forced.audit_warning


def test_a_stuck_scorer_does_not_hold_the_shutdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = Event()

    async def stuck(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        await asyncio.Event().wait()  # never set: only cancellation ends it

    monkeypatch.setattr(online, "score_answer", stuck)
    monkeypatch.setattr(threads, "SCORE_DRAIN_SECONDS", 0.2)
    home = tmp_path / "home"
    with client_for(home) as client:
        answer = answered(client, support.Q1)
        assert entered.wait(5)
        assert client.get(f"/api/answers/{answer['answer_id']}").json() == answer
        closing = time.monotonic()
    # The shutdown waited 0.2 s for the score, then cancelled it; it stores no observation.
    assert time.monotonic() - closing < 10
    with DuckDBLedger(home / "ledger.duckdb") as ledger:
        assert ledger.online_scores() == ()
        assert [a.answer_id for a in ledger.answers()] == [answer["answer_id"]]
