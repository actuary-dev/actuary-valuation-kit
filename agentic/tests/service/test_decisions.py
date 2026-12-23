"""A release leaves a signed receipt, and it is checked again before the answer is recorded."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from avk_agents.agents.fixtures.world import WorldGateway
from avk_agents.agents.gateway import ToolCallFailed
from avk_agents.config import Settings
from avk_agents.jobs.decisions import DecisionBook
from avk_agents.jobs.queue import JobQueue, NewRun
from avk_agents.schemas.decisions import DecisionReceipt, DecisionScope, RunStanding, Standing
from avk_agents.schemas.tools import ToolError
from avk_agents.service.app import create_app
from tests.agents import support
from tests.agents.test_selection import CLOSE, OPEN, QUESTION, Book
from tests.service.test_app import REVIEWER, app_for, decide_all, settings_for, settle
from tests.service.test_selection import pair, turn
from tests.storage.test_queue_contract import estimate

ASKER = {"X-AVK-User": "alice", "X-AVK-Role": "requester"}
OTHER = {"X-AVK-User": "bob", "X-AVK-Role": "requester"}
WITHDRAWN = "dec_" + "1" * 24


class Decided(Book):
    """The invented book with a standing the test sets, asked for just before a release."""

    def __init__(self) -> None:
        super().__init__()
        self.standing: dict[str, Standing] = {OPEN: "official", CLOSE: "official"}
        self.withdrawn: dict[str, tuple[str, ...]] = {}
        self.asked: Callable[[], None] = lambda: None

    def get_run_standing(self, run_ids: list[str]) -> dict[str, RunStanding]:
        self.asked()
        return {
            key: RunStanding(
                standing=self.standing.get(key, "research"), withdrawn=self.withdrawn.get(key, ())
            )
            for key in run_ids
            if key in self.runs
        }


def waiting(client: TestClient, **fields: Any) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """An external question that waits for its release: thread id, view and the card."""
    body = {"question": QUESTION, "selection": pair(), "tags": ["external"]} | fields
    key = client.post("/api/threads", json=body, headers=ASKER).json()["thread_id"]
    settle(client, key)
    view = client.get(f"/api/threads/{key}", headers=REVIEWER).json()
    (card,) = view["pending"]
    assert card["kind"] == "release_answer"
    return key, view, card


def test_a_release_leaves_a_receipt_for_exactly_this_answer(tmp_path: Path) -> None:
    with TestClient(app_for(tmp_path, Decided())) as client:
        key, view, card = waiting(client)
        final = decide_all(client, key, view)
        assert final["summary"]["status"] == "answered"
        answer = final["answer"]
        approval = answer["approvals"][-1]
        (raw,) = approval["receipts"]
        receipt = DecisionReceipt.model_validate(raw)
        assert receipt.permission == "release" and receipt.decision == "release"
        assert receipt.subject_sha256 == answer["audit"]["render_sha256"]
        assert receipt.scope.thread_id == key
        assert set(answer["extra"]["figure_run_ids"]) <= set(receipt.scope.run_ids)
        assert receipt.decided_by == REVIEWER["X-AVK-User"] and receipt.requester == "alice"
        assert receipt.independent and receipt.role == "reviewer"
        for name in ("decision_id", "decided_by", "requester", "role", "decided_at"):
            assert approval[name] == raw[name], name

        url = f"/api/decisions/{receipt.decision_id}"
        for reader in (REVIEWER, ASKER):
            shown = client.get(url, headers=reader).json()
            assert shown == {"receipt": raw, "revocations": [], "problem": None}
        assert client.get(url, headers=OTHER).status_code == 404

        # Only a reviewer withdraws it, with a receipt of its own; the answer stays as recorded.
        assert client.post(f"{url}/revoke", json={}, headers=ASKER).status_code == 403
        assert client.post(f"{url}/revoke", json={}, headers=OTHER).status_code == 404
        revoked = client.post(f"{url}/revoke", json={"note": "Wrong period"}, headers=REVIEWER)
        assert revoked.status_code == 200 and revoked.json()["linked"] == [receipt.decision_id]
        shown = client.get(url, headers=ASKER).json()
        assert shown["receipt"] == raw and shown["revocations"] == [revoked.json()]
        assert shown["problem"] == "decision was revoked"
        again = f"/api/decisions/{revoked.json()['decision_id']}/revoke"
        assert client.post(again, json={}, headers=REVIEWER).status_code == 422
        assert client.get("/api/answers/" + answer["answer_id"]).json() == answer


def test_an_external_answer_names_the_runs_that_are_not_official(tmp_path: Path) -> None:
    world = Decided()
    with TestClient(app_for(tmp_path, world)) as client:
        key, view, card = waiting(client)
        assert card["payload"]["run_standing"] == {OPEN: "official", CLOSE: "official"}
        assert not any("not official" in note for note in card["payload"]["caveats"])
        assert "not official" not in decide_all(client, key, view)["answer"]["markdown"]

        world.standing[OPEN] = "research"
        key, view, card = waiting(client)
        assert card["payload"]["run_standing"] == {OPEN: "research", CLOSE: "official"}
        words = f"cites runs that are not official (research: {OPEN})."
        assert any(words in note for note in card["payload"]["caveats"])
        answer = decide_all(client, key, view)["answer"]
        assert words in answer["markdown"]
        assert answer["extra"]["run_standing"] == {OPEN: "research", CLOSE: "official"}

        # An answer that needs no release records the standing too, without the caveat.
        answer = turn(client, selection=pair())["answer"]
        assert answer["extra"]["run_standing"] == {OPEN: "research", CLOSE: "official"}
        assert "not official" not in answer["markdown"] and not answer["approvals"]


def revoke_release(client: TestClient, world: Decided, key: str) -> None:
    """Withdraw the release at the last moment, when the renderer asks about the runs."""

    def withdraw() -> None:
        book: DecisionBook = client.app.state.wiring.decisions  # type: ignore[attr-defined]
        with book.queue._connect() as connection:
            rows = connection.execute("SELECT decision_id FROM decisions").fetchall()
        for row in rows:
            found = book.get(row["decision_id"])
            if found is not None and found.scope.thread_id == key and found.decision == "release":
                assert book.revoke(found.decision_id, "second-reviewer", None)

    world.asked = withdraw


def withdraw_run_decision(client: TestClient, world: Decided, key: str) -> None:
    world.withdrawn[OPEN] = (WITHDRAWN,)


def withdraw_designation(client: TestClient, world: Decided, key: str) -> None:
    world.standing[CLOSE] = "research"


def lose_the_engine(client: TestClient, world: Decided, key: str) -> None:
    def fail() -> None:
        raise ToolCallFailed(ToolError(code="unavailable", message="the engine server is down"))

    world.asked = fail


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (revoke_release, "The release does not hold: decision was revoked."),
        (
            withdraw_run_decision,
            f"A decision about {OPEN} was withdrawn or changed since the review.",
        ),
        (
            withdraw_designation,
            f"A decision about {CLOSE} was withdrawn or changed since the review.",
        ),
        (lose_the_engine, "could not be checked."),
    ],
)
def test_a_decision_withdrawn_before_rendering_stops_the_release(
    tmp_path: Path, change: Callable[[TestClient, Decided, str], None], reason: str
) -> None:
    world = Decided()
    with TestClient(app_for(tmp_path, world)) as client:
        key, view, _ = waiting(client)
        change(client, world, key)
        final = decide_all(client, key, view)
        assert final["summary"]["status"] == "insufficient_evidence"
        assert reason in final["reason"] and reason in final["answer"]["markdown"]
        assert not final["answer"]["appendix"] and not final["evidence"] and not final["draft"]
        assert "What is known" not in str(client.get("/api/answers").json())
        assert "answered" not in {a["status"] for a in client.get("/api/answers").json()}


def test_a_run_decision_withdrawn_before_the_review_does_not_block(tmp_path: Path) -> None:
    world = Decided()
    world.withdrawn[OPEN], world.standing[OPEN] = (WITHDRAWN,), "research"
    with TestClient(app_for(tmp_path, world)) as client:
        key, view, _ = waiting(client)
        final = decide_all(client, key, view)
        assert final["summary"]["status"] == "answered"
        assert f"research: {OPEN}" in final["answer"]["markdown"]


def test_a_card_stays_open_until_a_decision_has_its_receipt(tmp_path: Path) -> None:
    settings = Settings.from_env(home=tmp_path / "home").ensure()
    book = DecisionBook(JobQueue(settings.jobs_db), settings)
    asked: list[str] = []

    def receipt(card: dict[str, Any], thread_id: str, decision: Any) -> str:
        found = book.issue(
            permission="release",
            decision=decision,
            decided_by="ruth",
            role="reviewer",
            requester="alice",
            decided_at=datetime.now(UTC),
            scope=DecisionScope(
                thread_id=thread_id, render_sha256=card["payload"]["audit"]["render_sha256"]
            ),
        )
        book.record(found)
        return found.decision_id

    def decide(card: dict[str, Any]) -> dict[str, Any]:
        reply = support.approve_everything(card)
        if card["kind"] != "release_answer":
            return reply
        ids = [
            None,
            WITHDRAWN,
            receipt(card, "another-thread", "release"),
            receipt(card, "thread-1", "return_for_rework"),
            receipt(card, "thread-1", "release"),
        ]
        asked.append(card["interrupt_id"])
        return {**reply, "decision_id": ids[len(asked) - 1]}

    runtime = support.runtime(tmp_path, WorldGateway(Decided()), decisions=book)
    outcome = asyncio.run(support.ask(runtime, QUESTION, decide=decide, tags=("external",)))
    assert len(asked) == 5 and len(set(asked)) == 1
    assert outcome.status == "answered"
    (approval,) = [a for a in outcome.state["approvals"] if a.interrupt == "release_answer"]
    assert approval.decided_by == "ruth" and approval.receipts[0].scope.thread_id == "thread-1"


def test_a_return_for_rework_is_recorded_as_one(tmp_path: Path) -> None:
    with TestClient(app_for(tmp_path, Decided())) as client:
        key, _, card = waiting(client)
        reply = {
            "interrupt_id": card["interrupt_id"],
            "decision": "return_for_rework",
            "note": "State the period",
        }
        response = client.post(f"/api/threads/{key}/resume", json=reply, headers=REVIEWER)
        assert response.status_code == 200
        final = decide_all(client, key, settle(client, key))
        kinds = [a["receipts"][0]["decision"] for a in final["answer"]["approvals"]]
        assert final["summary"]["status"] == "answered"
        assert kinds == ["return_for_rework", "release"]
        assert final["answer"]["approvals"][0]["note"] == "State the period"


def test_engine_decisions_are_read_and_withdrawn_through_the_engine(tmp_path: Path) -> None:
    settings = settings_for(tmp_path)
    app = create_app(settings, worker=False, static=None)
    with TestClient(app) as client:
        book: DecisionBook = app.state.wiring.decisions
        spec = "a" * 64
        book.queue.create(
            kind="run",
            spec_sha256=spec,
            state="awaiting_approval",
            user_id="alice",
            role="requester",
            purpose="research",
            request={"tool": "submit_run"},
            estimate=estimate(),
            runs=[NewRun("run_0123456789abcdef", "run", {})],
            notes=(),
        )
        receipt = book.issue(
            permission="compute",
            decision="approve",
            decided_by="ruth",
            role="reviewer",
            requester="alice",
            decided_at=datetime.now(UTC),
            scope=DecisionScope(submit_tool="submit_run", request_sha256=spec, spec_sha256=spec),
        )
        book.record(receipt)
        url = f"/api/decisions/{receipt.decision_id}"
        assert client.get(url, headers=ASKER).json()["receipt"] == receipt.model_dump(mode="json")
        assert client.get(url, headers=OTHER).status_code == 404
        assert client.get(f"/api/decisions/{WITHDRAWN}", headers=REVIEWER).status_code == 404
        assert client.post(f"{url}/revoke", json={}, headers=ASKER).status_code == 403
        revoked = client.post(f"{url}/revoke", json={}, headers=REVIEWER)
        assert revoked.status_code == 200 and revoked.json()["permission"] == "compute"
        assert client.get(url, headers=REVIEWER).json()["problem"] == "decision was revoked"
