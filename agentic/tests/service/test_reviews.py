"""The reviewer workbench API over the invented demo world (plan 8.5, 11 M1, 14; WP14).

A requester asks two questions in a temporary home; reviewers then work the queue through the
HTTP API. The four-eyes rule and the digest check are enforced by the service, whatever the
client sends. No review is stored outside the temporary home.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from avk_agents.agents.fixtures.world import DemoWorld
from tests.agents import support
from tests.service.test_app import ANALYST, REVIEWER, VIEWER, app_for, decide_all, settle

pytestmark = pytest.mark.integration

SECOND = {"X-AVK-User": "second-reviewer", "X-AVK-Role": "reviewer"}
SCORES = {"clarity": 4, "caveats": 4, "no_over_claiming": 5, "overall": 4}


def answered(client: TestClient, question: str) -> dict[str, Any]:
    started = client.post("/api/threads", json={"question": question}, headers=ANALYST)
    assert started.status_code == 200, started.text
    thread_id = started.json()["thread_id"]
    view = decide_all(client, thread_id, settle(client, thread_id))
    assert view["summary"]["status"] == "answered"
    answer: dict[str, Any] = view["answer"]
    return answer


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


@pytest.fixture
def client(home: Path) -> Iterator[TestClient]:
    with TestClient(app_for(home, DemoWorld())) as test_client:
        yield test_client


def body(item: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return {
        "answer_id": item["answer_id"],
        "answer_sha256": item["answer_sha256"],
        "verdict": "sign_off",
        "scores": SCORES,
        **changes,
    }


def test_a_reviewer_works_the_queue_under_the_four_eyes_rule(
    client: TestClient, home: Path
) -> None:
    first = answered(client, support.Q1)
    second = answered(client, support.Q2)

    queue = client.get("/api/reviews/queue").json()
    assert (queue["released"], queue["reviewed"], queue["signed_off"]) == (2, 0, 0)
    # Unflagged and unreviewed: the review section, oldest answer first.
    assert [item["answer_id"] for item in queue["items"]] == [
        first["answer_id"],
        second["answer_id"],
    ]
    item = queue["items"][0]
    assert item["section"] == "review" and item["flags"] == [] and item["current"] is None
    assert item["requester_id"] == "demo-analyst" and len(item["answer_sha256"]) == 64

    # Only a reviewer who did not ask the question may review it.
    for headers in (
        ANALYST,
        VIEWER,
        {"X-AVK-User": "admin-1", "X-AVK-Role": "admin"},
        {"X-AVK-User": "demo-analyst", "X-AVK-Role": "reviewer"},
        {"X-AVK-User": "Demo-Analyst", "X-AVK-Role": "reviewer"},
    ):
        refused = client.post("/api/reviews", json=body(item), headers=headers)
        assert refused.status_code == 403, (headers, refused.text)
    # The digest the reviewer read must match the answer as it stands.
    stale = client.post("/api/reviews", json=body(item, answer_sha256="0" * 64), headers=REVIEWER)
    assert stale.status_code == 409 and "changed" in stale.json()["message"]
    missing = body(item, answer_id="ans_" + "0" * 24)
    assert client.post("/api/reviews", json=missing, headers=REVIEWER).status_code == 404
    invalid = client.post("/api/reviews", json=body(item, verdict="reject"), headers=REVIEWER)
    assert invalid.status_code == 422  # a rejection needs its failure category
    assert client.get("/api/reviews").json() == []

    signed = client.post("/api/reviews", json=body(item), headers=REVIEWER)
    assert signed.status_code == 201, signed.text
    record = signed.json()
    assert record["reviewer_id"] == "demo-reviewer" and record["requester_id"] == "demo-analyst"
    assert record["answer_sha256"] == item["answer_sha256"] and record["supersedes"] is None

    queue = client.get("/api/reviews/queue").json()
    assert (queue["reviewed"], queue["signed_off"]) == (1, 1)
    assert [entry["section"] for entry in queue["items"]] == ["review", "reviewed"]
    assert queue["items"][1]["current"]["review_id"] == record["review_id"]

    # A second reviewer disagrees: the rejection supersedes the sign-off; nothing is deleted.
    rejection = body(item, verdict="reject", failure="wrong_driver", comment="Names the wrong step")
    rejected = client.post("/api/reviews", json=rejection, headers=SECOND)
    assert rejected.status_code == 201, rejected.text
    assert rejected.json()["supersedes"] == record["review_id"]
    history = client.get("/api/reviews", params={"answer_id": first["answer_id"]}).json()
    assert [entry["review_id"] for entry in history] == [
        record["review_id"],
        rejected.json()["review_id"],
    ]
    assert client.get("/api/reviews", params={"answer_id": second["answer_id"]}).json() == []
    queue = client.get("/api/reviews/queue").json()
    assert (queue["reviewed"], queue["signed_off"]) == (1, 0)
    assert queue["items"][1]["reviews"] == 2
    assert queue["items"][1]["current"]["verdict"] == "reject"


def test_in_the_studio_nobody_reviews_their_own_answer(client: TestClient) -> None:
    def become(user: str, role: str) -> None:
        named = client.post("/api/agents/identity", json={"user": user, "role": role})
        assert named.status_code == 200, named.text

    answered(client, support.Q1)  # asked by demo-analyst
    item = client.get("/api/agents/reviews/queue").json()["items"][0]
    become("demo-analyst", "reviewer")
    own = client.post("/api/agents/reviews", json=body(item), headers=REVIEWER)
    assert own.status_code == 403, own.text  # the headers of a page count for nothing here
    become("demo-reviewer", "reviewer")
    signed = client.post("/api/agents/reviews", json=body(item))
    assert signed.status_code == 201 and signed.json()["reviewer_id"] == "demo-reviewer"


def test_reviews_survive_a_restart_in_the_workspace(home: Path) -> None:
    world = DemoWorld()
    with TestClient(app_for(home, world)) as client:
        item = (answered(client, support.Q1), client.get("/api/reviews/queue").json())[1]
        signed = client.post("/api/reviews", json=body(item["items"][0]), headers=REVIEWER)
        assert signed.status_code == 201
    assert (home / "reviews.duckdb").is_file() and (home / "ledger.duckdb").is_file()
    with TestClient(app_for(home, world)) as client:
        queue = client.get("/api/reviews/queue").json()
        assert queue["signed_off"] == 1
        assert queue["items"][0]["current"]["review_id"] == signed.json()["review_id"]


def test_review_routes_are_in_the_contract(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths["/api/reviews"]) == {"get", "post"}
    assert set(paths["/api/reviews/queue"]) == {"get"}


def test_the_evaluators_flags_send_answers_to_the_annotation_queue() -> None:
    """Qualified by the critic, a failed A10 and a policy number in the caveats are each flagged;
    a clean pass carries no flag (service.reviews.review_flags)."""
    from datetime import UTC, datetime

    from avk_agents.schemas.plan import AnswerRecord, AuditCheck, AuditReport
    from avk_agents.service.reviews import review_flags

    def record(
        verdict: str, checks: list[AuditCheck], caveats: tuple[str, ...] = ()
    ) -> AnswerRecord:
        audit = AuditReport.model_validate(
            {"verdict": verdict, "checks": checks, "caveats": caveats}
        )
        return AnswerRecord.model_validate(
            {
                "answer_id": "ans_" + "1" * 24,
                "thread_id": "t",
                "question": "Why did reserves rise?",
                "user_id": "demo-analyst",
                "status": "answered",
                "verdict": verdict,
                "markdown": "Reserves rose.",
                "draft_sha256": "0" * 64,
                "evidence_ids": (),
                "appendix": (),
                "citations": (),
                "approvals": (),
                "audit": audit,
                "created_at": datetime(2026, 12, 1, tzinfo=UTC),
            }
        )

    a10 = AuditCheck(check="A10", passed=True, detail="ok")
    critic = AuditCheck(check="critic", passed=True, detail="Advisory caveats added")
    assert review_flags(record("pass", [a10])) == ()
    assert review_flags(record("qualified", [a10, critic])) == (
        "audit_qualified",
        "critic_downgrade",
    )
    stale = AuditCheck(check="A10", passed=True, detail="ok", offending=("ps_0123456789ab",))
    assert review_flags(record("pass", [stale])) == ("citation_warning",)
    assert review_flags(record("pass", [])) == ("citation_warning",)
    leaked = record("pass", [a10], caveats=("Policy UL000123 lapsed.",))
    assert review_flags(leaked) == ("privacy_warning",)
