"""The job queue's contract on SQLite and on Postgres (plan sections 6.1 and 12; WP18).

One suite, two backends: the same job ids, idempotency rules and state machine. Job ids are
`job_` plus the first 16 hex digits of sha256("<spec hash>#<attempt>"), so the first attempt of
spec "a"*64 is `job_id_for("a"*64, 1)` in either store.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import pytest

from avk_agents.config import Settings
from avk_agents.jobs.decisions import SCHEMA as DECISION_SCHEMA
from avk_agents.jobs.decisions import DecisionBook
from avk_agents.jobs.estimator import Estimator
from avk_agents.jobs.limits import DEFAULT_LIMITS, RunShape
from avk_agents.jobs.queue import SCHEMA as QUEUE_SCHEMA
from avk_agents.jobs.queue import TERMINAL, JobQueue, JobRow, NewRun, StoredApproval, job_id_for
from avk_agents.jobs.queue_postgres import PostgresJobQueue
from avk_agents.schemas.decisions import DecisionScope
from avk_agents.schemas.engine import CostEstimate
from avk_agents.schemas.plan import ApprovalRecord

from .conftest import POSTGRES, Database

SPEC = "a" * 64
OTHER = "b" * 64
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
Factory = Callable[[], JobQueue]


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=POSTGRES)])
def queues(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Factory]:
    """Opens queue instances on one store: several instances stand for several workers."""
    if request.param == "sqlite":
        yield lambda: JobQueue(tmp_path / "jobs.sqlite")
        return
    database: Database = request.getfixturevalue("database")
    yield lambda: PostgresJobQueue(database.url, schema=database.schema)


def estimate() -> CostEstimate:
    shape = RunShape(product="TERM", policies=29, months=372, cases=0)
    return Estimator().estimate([shape], DEFAULT_LIMITS["requester"])


def submit(
    queue: JobQueue, spec: str = SPEC, *, state: str = "queued", user: str = "alice"
) -> tuple[JobRow, bool]:
    return queue.create(
        kind="run",
        spec_sha256=spec,
        state=state,
        user_id=user,
        role="requester",
        purpose="contract test",
        request={"tool": "submit_run", "spec": spec[:8]},
        estimate=estimate(),
        runs=[
            NewRun("run_0123456789abcdef", "run", {"label": "first"}),
            NewRun("run_fedcba9876543210", "run", {"label": "second"}),
        ],
        notes=("submitted",),
    )


def test_submit_claim_and_complete(queues: Factory) -> None:
    queue = queues()
    job, created = submit(queue)
    assert created and job.job_id == job_id_for(SPEC, 1) and job.state == "queued"
    assert job.request == {"spec": "aaaaaaaa", "tool": "submit_run"} and job.notes == ("submitted",)
    assert [(r.position, r.state) for r in queue.runs(job.job_id)] == [
        (0, "pending"),
        (1, "pending"),
    ]
    assert queue.active_count("alice") == 1

    claimed = queue.claim_next()
    assert claimed is not None and claimed.job_id == job.job_id
    assert claimed.state == "validating" and claimed.started_at is not None
    assert queue.claim_next() is None  # one queued job, claimed once

    for position, seconds in ((0, 1.5), (1, 2.25)):
        queue.update_run(job.job_id, position, state="completed", seconds=seconds)
    queue.add_note(job.job_id, "ingested")
    queue.add_note(job.job_id, "ingested")  # a note is kept once
    queue.set_state(job.job_id, "completed", stage="completed")
    done = queue.get(job.job_id)
    assert done is not None and done.state in TERMINAL and done.finished_at is not None
    assert done.notes == ("submitted", "ingested") and done.stage == "completed"
    assert queue.active_count("alice") == 0
    # Two observations for the estimator: 1.5 s and 2.25 s, ordered by run id.
    assert [(r, s) for r, _, s in queue.completed_observations()] == [
        ("run_0123456789abcdef", 1.5),
        ("run_fedcba9876543210", 2.25),
    ]
    with pytest.raises(ValueError):
        queue.update_run(job.job_id, 0, owner="mallory")
    with pytest.raises(KeyError):
        queue.run(job.job_id, 7)


def test_decision_book_contract(queues: Factory, tmp_path: Path) -> None:
    settings = Settings.from_env(home=tmp_path)
    queue = queues()
    job, _ = submit(queue, state="awaiting_approval")
    run_id = queue.runs(job.job_id)[0].run_id
    book = DecisionBook(queue, settings)
    receipt = book.issue(
        permission="compute",
        decision="approve",
        decided_by="reviewer",
        role="reviewer",
        requester="alice",
        decided_at=NOW,
        expires_at=NOW + timedelta(hours=1),
        scope=DecisionScope(
            submit_tool="submit_run",
            request_sha256=OTHER,
            spec_sha256=SPEC,
            products=("TERM",),
            run_ids=(run_id,),
        ),
    )
    book.record(receipt)
    book = DecisionBook(queues(), settings)
    assert receipt.independent
    assert book.get(receipt.decision_id) == receipt
    assert book.for_subject(SPEC) == (receipt,)
    assert book.for_run(run_id) == (receipt,)
    assert book.check(receipt.decision_id, "compute", SPEC, "reviewer", NOW)[0]
    assert not book.check(receipt.decision_id, "compute", OTHER, "reviewer", NOW)[0]
    assert not book.check(receipt.decision_id, "basis", SPEC, "reviewer", NOW)[0]
    assert not book.check(receipt.decision_id, "release", SPEC, "reviewer", NOW)[0]
    assert not book.check(receipt.decision_id, "compute", SPEC, "admin", NOW)[0]
    assert not book.check(
        receipt.decision_id, "compute", SPEC, "reviewer", NOW + timedelta(hours=1)
    )[0]
    book.use(job.job_id, receipt.decision_id, NOW)
    assert book.used(job.job_id) == ((receipt.decision_id, NOW),)
    revocation = book.revoke(receipt.decision_id, "another-reviewer", "Withdraw decision")
    assert revocation is not None and revocation.linked == (receipt.decision_id,)
    assert book.get(receipt.decision_id) == receipt
    assert not book.check(receipt.decision_id, "compute", SPEC, "reviewer", NOW)[0]


def test_old_sqlite_queue_and_tampered_receipts(tmp_path: Path) -> None:
    settings = Settings.from_env(home=tmp_path)
    with sqlite3.connect(settings.jobs_db) as db:
        db.executescript(QUEUE_SCHEMA.removesuffix(DECISION_SCHEMA))
        approval = {
            "interrupt": "approve_compute",
            "decision": "approve",
            "decided_by": "reviewer",
            "role": "reviewer",
            "decided_at": NOW.isoformat(),
            "spec_sha256": SPEC,
        }
        db.execute(
            "INSERT INTO approval_records VALUES (?, ?, ?, ?, ?, ?)",
            ("apr_legacy", SPEC, OTHER, "alice", None, json.dumps(approval)),
        )
    queue = JobQueue(settings.jobs_db)
    (legacy,) = queue.approvals(SPEC)
    assert legacy.record.receipts == () and legacy.record.decision_id is None
    book = DecisionBook(queue, settings)
    receipt = book.issue(
        permission="release",
        decision="release",
        decided_by="reviewer",
        role="reviewer",
        requester="alice",
        decided_at=NOW,
        scope=DecisionScope(thread_id="thread", render_sha256=SPEC),
        note="Review from C:/private/notes.txt with token=private-value",
    )
    assert receipt.note and "private" not in receipt.note
    book.record(receipt)
    assert book.check(receipt.decision_id, "release", SPEC, "reviewer", NOW)[0]
    assert not book.check(receipt.decision_id, "release", OTHER, "reviewer", NOW)[0]
    body = receipt.model_dump(mode="json")
    changes = {
        "decision_id": "dec_" + "1" * 24,
        "digest": OTHER,
        "signature": OTHER,
        "permission": "basis",
        "decision": "return_for_rework",
        "decided_by": "different",
        "role": "admin",
        "requester": "different",
        "independent": False,
        "designated": True,
        "decided_at": (NOW - timedelta(minutes=1)).isoformat(),
        "expires_at": NOW.isoformat(),
        "scope": body["scope"] | {"thread_id": "another"},
        "subject_sha256": OTHER,
        "linked": [receipt.decision_id],
        "note": "Changed",
    }
    assert changes.keys() == body.keys()
    for field, value in changes.items():
        with sqlite3.connect(settings.jobs_db) as db:
            db.execute(
                "UPDATE decisions SET receipt_json = ? WHERE decision_id = ?",
                (json.dumps(body | {field: value}), receipt.decision_id),
            )
        assert not book.check(receipt.decision_id, "release", SPEC, "reviewer", NOW)[0], field


def test_a_changed_revocation_does_not_restore_the_approval(tmp_path: Path) -> None:
    settings = Settings.from_env(home=tmp_path)
    book = DecisionBook(JobQueue(settings.jobs_db), settings)
    receipt = book.issue(
        permission="release",
        decision="release",
        decided_by="reviewer",
        role="reviewer",
        requester="alice",
        decided_at=NOW,
        scope=DecisionScope(thread_id="thread", render_sha256=SPEC),
    )
    book.record(receipt)
    withdrawn = book.revoke(receipt.decision_id, "reviewer", None)
    assert withdrawn is not None
    for change in ("revokes = NULL", "revokes = 'dec_other'", "receipt_json = '{}'"):
        with sqlite3.connect(settings.jobs_db) as db:
            db.execute(
                f"UPDATE decisions SET {change} WHERE decision_id = ?", (withdrawn.decision_id,)
            )
        assert not book.check(receipt.decision_id, "release", SPEC, "reviewer", NOW)[0], change
        view = book.view(receipt.decision_id)
        assert view is not None and view.receipt == receipt and view.problem, change


def test_withdrawn_decisions_are_named_for_the_runs_they_cover(tmp_path: Path) -> None:
    settings = Settings.from_env(home=tmp_path)
    book = DecisionBook(JobQueue(settings.jobs_db), settings)
    run_id = "run_0123456789abcdef"

    def issue(permission: Literal["compute", "release"]) -> str:
        compute = permission == "compute"
        receipt = book.issue(
            permission=permission,
            decision="approve" if compute else "release",
            decided_by="reviewer",
            role="reviewer",
            requester="alice",
            decided_at=NOW,
            scope=DecisionScope(
                submit_tool="submit_run", request_sha256=OTHER, spec_sha256=SPEC, run_ids=(run_id,)
            )
            if compute
            else DecisionScope(thread_id="thread", render_sha256=OTHER, run_ids=(run_id,)),
        )
        book.record(receipt)
        return receipt.decision_id

    compute, release = issue("compute"), issue("release")
    assert book.withdrawn(run_id) == ()
    # Withdrawing the release of one answer says nothing about the run it cites.
    assert book.revoke(release, "reviewer", None) and book.withdrawn(run_id) == ()
    withdrawn = book.revoke(compute, "reviewer", None)
    assert withdrawn is not None and book.withdrawn(run_id) == (compute,)
    with sqlite3.connect(settings.jobs_db) as db:
        db.execute(
            "UPDATE decisions SET receipt_json = '{}' WHERE decision_id = ?",
            (withdrawn.decision_id,),
        )
    assert book.withdrawn(run_id) == (withdrawn.decision_id,)


def test_a_decision_used_by_one_job_does_not_release_another(tmp_path: Path) -> None:
    settings = Settings.from_env(home=tmp_path)
    queue = JobQueue(settings.jobs_db)
    book = DecisionBook(queue, settings)
    first, _ = submit(queue, state="awaiting_approval")
    second, _ = submit(queue, OTHER, state="awaiting_approval")
    book.use(first.job_id, "dec_" + "1" * 24, NOW)
    with sqlite3.connect(settings.jobs_db) as db:
        db.execute("UPDATE decision_uses SET job_id = ?", (second.job_id,))
    assert book.used(first.job_id) == () and book.used(second.job_id) == ()


@pytest.mark.parametrize(
    ("decided", "used", "expires", "refusal"),
    [
        (0, 0, 60, None),
        (2, 2, 60, None),  # the worker's clock is behind the service's
        (0, -2, 60, None),  # the service that queued the job is behind the one that decided
        (-3600, 3600, 7200, "the queued decision is missing or invalid"),
        (-7200, -3600, 7200, "the queued decision is missing or invalid"),
        (3600, 0, 7200, "decision had not been made at the time of use"),
        (-10, 0, -1, "decision expired"),
        (-10, 0, 0, "decision expired"),
    ],
)
def test_dispatch_allows_a_small_clock_difference_and_no_late_use(
    tmp_path: Path, decided: int, used: int, expires: int, refusal: str | None
) -> None:
    settings = Settings.from_env(home=tmp_path)
    queue = JobQueue(settings.jobs_db)
    book = DecisionBook(queue, settings)
    job, _ = submit(queue)
    job = replace(
        job, estimate=job.estimate.model_copy(update={"requires_approval_by": "reviewer"})
    )
    run_id = "run_0123456789abcdef"
    now = datetime.now(UTC)
    receipt = book.issue(
        permission="compute",
        decision="approve",
        decided_by="ruth",
        role="reviewer",
        requester="alice",
        decided_at=now + timedelta(seconds=decided),
        expires_at=now + timedelta(seconds=expires),
        scope=DecisionScope(
            submit_tool="submit_run", request_sha256=OTHER, spec_sha256=SPEC, run_ids=(run_id,)
        ),
    )
    book.record(receipt)
    book.use(job.job_id, receipt.decision_id, now + timedelta(seconds=used))
    assert book.dispatch_refusal(job, run_id) == refusal


def test_resubmission_is_idempotent_until_a_terminal_failure(queues: Factory) -> None:
    queue = queues()
    first, created = submit(queue)
    again, created_again = submit(queues())  # another instance (another worker) sees it too
    assert created and not created_again and again.job_id == first.job_id
    assert first.job_id == job_id_for(SPEC, 1) and first.attempt == 1
    queue.set_state(first.job_id, "completed")
    still, created_still = submit(queue)
    assert not created_still and still.job_id == first.job_id  # completed jobs are reused
    for attempt, ending in ((2, "failed"), (3, "cancelled"), (4, "timed_out")):
        latest = queue.latest_for_spec(SPEC)
        assert latest is not None
        queue.set_state(latest.job_id, ending, error=f"{ending} in test")
        retry, created_retry = submit(queue)
        assert created_retry and retry.attempt == attempt
        assert retry.job_id == job_id_for(SPEC, attempt)
        assert queue.latest_for_spec(SPEC) == retry
        assert {run.run_id for run in queue.runs(retry.job_id)} == {
            "run_0123456789abcdef",
            "run_fedcba9876543210",
        }
    assert queue.latest_for_spec(OTHER) is None


def test_concurrent_submissions_of_one_spec_create_one_job(queues: Factory) -> None:
    queues()  # the store exists before the workers open it
    barrier = threading.Barrier(6)

    def one(_: int) -> tuple[str, bool]:
        queue = queues()
        barrier.wait(10)
        job, created = submit(queue)
        return job.job_id, created

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(one, range(6)))
    assert {job for job, _ in results} == {job_id_for(SPEC, 1)}
    assert sum(created for _, created in results) == 1


def test_cancel_before_and_after_claim(queues: Factory) -> None:
    queue = queues()
    waiting, _ = submit(queue, OTHER, state="awaiting_approval")
    cancelled = queue.request_cancel(waiting.job_id)
    assert cancelled is not None and cancelled.state == "cancelled" and cancelled.cancel_requested
    assert cancelled.finished_at is not None
    assert {r.state for r in queue.runs(waiting.job_id)} == {"cancelled"}
    assert not queue.release(waiting.job_id)  # a cancelled job never runs

    running, _ = submit(queue)
    assert queue.claim_next() is not None
    flagged = queue.request_cancel(running.job_id)
    # A claimed job keeps running until its worker sees the flag and stops it.
    assert flagged is not None and flagged.state == "validating" and flagged.cancel_requested
    assert queue.cancel_requested(running.job_id)
    assert {r.state for r in queue.runs(running.job_id)} == {"pending"}
    queue.set_state(running.job_id, "cancelled", stage="cancelled")
    retry, created = submit(queue)
    assert created and retry.attempt == 2


def test_a_cancelled_queued_job_is_never_claimed(queues: Factory) -> None:
    queue = queues()
    job, _ = submit(queue)
    cancelled = queue.request_cancel(job.job_id)
    assert cancelled is not None and cancelled.state == "cancelled"
    assert {r.state for r in queue.runs(job.job_id)} == {"cancelled"}
    assert queue.claim_next() is None


def test_timeouts_end_the_attempt(queues: Factory) -> None:
    queue = queues()
    job, _ = submit(queue)
    assert queue.claim_next() is not None
    queue.set_state(job.job_id, "timed_out", stage="timed_out", error="hard limit 60 s")
    ended = queue.get(job.job_id)
    assert ended is not None and ended.state == "timed_out" and ended.error == "hard limit 60 s"
    assert ended.finished_at is not None and ended.elapsed() >= 0.0
    assert queue.active_count("alice") == 0
    retry, created = submit(queue)
    assert created and retry.job_id == job_id_for(SPEC, 2) and retry.state == "queued"


def test_approval_gates_the_claim(queues: Factory) -> None:
    queue = queues()
    waiting, _ = submit(queue, OTHER, state="awaiting_approval")
    queued, _ = submit(queue)
    assert queue.active_count("alice") == 1  # awaiting approval does not count (G-9)
    claimed = queue.claim_next()
    assert claimed is not None and claimed.job_id == queued.job_id
    assert claimed.state == "validating" and claimed.started_at is not None
    assert queue.claim_next() is None
    assert queue.release(waiting.job_id) and not queue.release(waiting.job_id)
    released = queue.claim_next()
    assert released is not None and released.job_id == waiting.job_id


def test_two_workers_never_claim_the_same_job(queues: Factory) -> None:
    """Twenty queued jobs, four workers claiming at once: each job is claimed exactly once."""
    setup = queues()
    specs = [f"{index:064x}" for index in range(20)]
    for spec in specs:
        submit(setup, spec)
    barrier = threading.Barrier(4)

    def worker(_: int) -> list[str]:
        queue = queues()
        barrier.wait(10)
        claimed: list[str] = []
        while (job := queue.claim_next()) is not None:
            claimed.append(job.job_id)
        return claimed

    with ThreadPoolExecutor(max_workers=4) as pool:
        claims = [job for batch in pool.map(worker, range(4)) for job in batch]
    assert sorted(claims) == sorted(job_id_for(spec, 1) for spec in specs)
    assert len(claims) == len(set(claims)) == 20
    assert all((job := setup.get(j)) is not None and job.state == "validating" for j in claims)


def test_requests_and_approvals(queues: Factory) -> None:
    queue = queues()
    job, _ = submit(queue)
    queue.record_request("r" * 64, "submit_run", SPEC, "alice")
    queue.record_request("r" * 64, "submit_run", SPEC, "bob")  # bob's request joins the job
    queue.record_request("r" * 64, "submit_run", SPEC, "bob")
    assert queue.submitted(SPEC, "bob") and not queue.submitted(SPEC, "carol")
    resolved = queue.resolve_request("r" * 64)
    assert resolved is not None and resolved[0] == SPEC and set(resolved[1]) == {"alice", "bob"}
    assert queue.resolve_request("x" * 64) is None
    assert [j.job_id for j in queue.list_jobs(user_id="bob")] == [job.job_id]
    assert queue.list_jobs(user_id="carol") == []

    record = ApprovalRecord(
        interrupt="approve_compute",
        decision="approve",
        decided_by="rita",
        role="reviewer",
        decided_at=NOW,
        spec_sha256=SPEC,
        approval_token="signed-token",
    )
    stored = StoredApproval("appr_0001", SPEC, "r" * 64, "alice", None, record)
    queue.record_approval(stored)
    queue.record_approval(stored)  # recorded once
    (kept,) = queue.approvals(SPEC)
    assert kept.approval_id == "appr_0001" and kept.request_sha256 == "r" * 64
    assert kept.record.approval_token is None  # the token itself is never stored


def test_the_service_opens_the_queue_its_settings_name(tmp_path: Path) -> None:
    from avk_agents.jobs.queue import open_queue

    settings = Settings.from_env(home=tmp_path / "home")
    assert settings.database_url is None
    queue = open_queue(settings)
    assert type(queue) is JobQueue and queue.path == settings.jobs_db
