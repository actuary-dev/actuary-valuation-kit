"""Approval tokens, guardrails, the cost estimator, the job queue and the engine lock
(plan sections 2.4, 6.1 and 8.5; guardrails G-1 to G-11)."""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from avk_agents.config import Settings
from avk_agents.jobs import approvals
from avk_agents.jobs.estimator import PROCESS_SECONDS, Coefficients, Estimator, Observation
from avk_agents.jobs.limits import (
    DEFAULT_LIMITS,
    Limits,
    RunShape,
    classify,
    entitlement_violations,
    job_violations,
    shape_violations,
    timeouts,
)
from avk_agents.jobs.lock import engine_lock
from avk_agents.jobs.queue import JobQueue, NewRun, job_id_for
from avk_agents.schemas.engine import CostEstimate
from avk_agents.schemas.tools import Principal

SPEC = "a" * 64
OTHER_SPEC = "b" * 64
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
REQUESTER = DEFAULT_LIMITS["requester"]


@pytest.fixture
def home(tmp_path: Path) -> Settings:
    return Settings.from_env(home=tmp_path / "home").ensure()


# Approval tokens (adversarial) --------------------------------------------------------------


def token(
    settings: Settings, *, role: str = "reviewer", user: str = "alice", hours: int = 1
) -> str:
    return approvals.sign(
        settings,
        spec_sha256=SPEC,
        user_id=user,
        role=role,  # type: ignore[arg-type]
        expires_at=NOW + timedelta(hours=hours),
    )


def check(settings: Settings, value: str | None, **changes: object) -> tuple[bool, str]:
    arguments: dict[str, object] = {
        "spec_sha256": SPEC,
        "user_id": "alice",
        "required": "reviewer",
        "now": NOW,
    }
    arguments.update(changes)
    return approvals.verify(settings, value, **arguments)  # type: ignore[arg-type]


def test_valid_token(home: Settings) -> None:
    assert check(home, token(home)) == (True, "approved")
    # An admin outranks a reviewer; a reviewer approves requester-level jobs too.
    assert check(home, token(home, role="admin"))[0]
    assert check(home, token(home), required="requester")[0]
    assert check(home, None, required="none") == (True, "no approval required")


def test_token_for_another_spec_is_refused(home: Settings) -> None:
    assert check(home, token(home), spec_sha256=OTHER_SPEC) == (
        False,
        "approval token is for another spec",
    )


def test_token_for_another_user_is_refused(home: Settings) -> None:
    assert check(home, token(home), user_id="mallory") == (
        False,
        "approval token is for another user",
    )


def test_expired_token_is_refused(home: Settings) -> None:
    value = token(home, hours=1)
    assert check(home, value, now=NOW + timedelta(hours=1)) == (False, "approval token expired")
    assert check(home, value, now=NOW + timedelta(minutes=59))[0]


def test_role_too_low_is_refused(home: Settings) -> None:
    assert check(home, token(home, role="requester")) == (
        False,
        "approval needs role reviewer, token carries requester",
    )
    assert not check(home, token(home, role="viewer"), required="requester")[0]


def test_tampered_tokens_are_refused(home: Settings) -> None:
    value = token(home, role="requester")
    head, mac = value.split(".")
    # Raise the role in the payload, keeping the signature: the MAC no longer matches.
    payload = approvals._unb64(head).replace(b'"requester"', b'"admin"')
    forged = f"{approvals._b64(payload)}.{mac}"
    assert check(home, forged) == (False, "approval token signature invalid")
    flipped = mac[:-1] + ("0" if mac[-1] != "0" else "1")
    assert check(home, f"{head}.{flipped}", required="requester") == (
        False,
        "approval token signature invalid",
    )
    assert check(home, None) == (False, "approval token missing")
    assert check(home, "not-a-token")[1] in (
        "approval token malformed",
        "approval token signature invalid",
    )


def test_token_from_another_workspace_is_refused(home: Settings, tmp_path: Path) -> None:
    other = Settings.from_env(home=tmp_path / "other").ensure()
    assert check(home, token(other)) == (False, "approval token signature invalid")


def test_signing_key_is_stable_and_checked(home: Settings) -> None:
    key = approvals.signing_key(home)
    assert len(key) == approvals.KEY_SIZE and approvals.signing_key(home) == key
    approvals.key_path(home).write_bytes(b"short")
    with pytest.raises(approvals.ApprovalError):
        approvals.signing_key(home)


def test_who_may_approve() -> None:
    assert not approvals.may_approve("viewer", "requester")
    assert approvals.may_approve("requester", "requester")
    assert not approvals.may_approve("requester", "reviewer")
    assert approvals.may_approve("reviewer", "reviewer") and approvals.may_approve(
        "admin", "reviewer"
    )


# Guardrails ----------------------------------------------------------------------------------


def shape(**changes: object) -> RunShape:
    base = RunShape(product="TERM", policies=29, months=372, cases=0)
    return replace(base, **changes)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("shapes", "expected"),
    [
        # 29 policies, 1 projection, nothing derived: light, no approval (G-3).
        ([shape()], ("light", "none")),
        # 2 cases: (1 + 2) = 3 projections > 2 light projections.
        ([shape(cases=2)], ("standard", "requester")),
        ([shape(derived_inputs=True)], ("standard", "requester")),
        ([shape(policies=1001)], ("standard", "requester")),
        # Two light runs in one job: 1 + 1 = 2 projections, still light.
        ([shape(), shape()], ("light", "none")),
        ([shape(), shape(), shape()], ("standard", "requester")),
        ([shape(policies=20_001)], ("heavy", "reviewer")),
        ([shape(output_detail="policy_month")], ("heavy", "reviewer")),
        ([shape(diagnostics=True)], ("heavy", "reviewer")),
    ],
)
def test_compute_class(shapes: list[RunShape], expected: tuple[str, str]) -> None:
    assert classify(shapes, REQUESTER, cold_compile_risk=False) == expected


def test_cold_compile_and_reviewer_requests_are_heavy() -> None:
    assert classify([shape()], REQUESTER, cold_compile_risk=True) == ("heavy", "reviewer")
    assert classify([shape()], REQUESTER, cold_compile_risk=False, needs_reviewer=True) == (
        "heavy",
        "reviewer",
    )


def test_shape_limits() -> None:
    assert shape_violations(shape(), REQUESTER) == []
    (g1,) = shape_violations(shape(policies=100_001), REQUESTER)
    assert g1.startswith("G-1")
    # 26 cases: 1 + 26 = 27 projections > 26.
    (g2,) = shape_violations(shape(cases=26), REQUESTER)
    assert g2 == "G-2: 27 projections exceed 26 per job"
    assert shape_violations(shape(cases=25), REQUESTER) == []
    assert shape_violations(shape(diagnostics=True, policies=501), REQUESTER)[0].startswith("G-7")
    assert shape_violations(shape(output_detail="policy_month", policies=5001), REQUESTER)
    # Projections add up across the runs of one job: 14 + 14 = 28 > 26.
    assert job_violations([shape(cases=13), shape(cases=13)], REQUESTER) == [
        "G-2: 28 projections exceed 26 per job"
    ]


def test_entitlement() -> None:
    term_only = Principal(user_id="alice", products=("TERM",))
    assert entitlement_violations(term_only, "TERM") == []
    assert entitlement_violations(term_only, "UNIT_LINKED") == [
        "G-11: alice is not entitled to UNIT_LINKED"
    ]


def test_roles_and_overrides() -> None:
    limits = Limits()
    assert not limits.for_role("viewer").may_submit
    assert limits.for_role("reviewer").may_approve and not limits.for_role("requester").may_approve
    assert limits.for_role("admin").allow_cold_compile
    assert not limits.for_role("nobody").may_submit  # an unknown role has viewer rights
    tight = limits.with_role("requester", hard_timeout_seconds=5.0)
    assert tight.for_role("requester").hard_timeout_seconds == 5.0
    assert limits.for_role("requester").hard_timeout_seconds is None


def test_timeouts() -> None:
    estimate = CostEstimate(
        compute_class="light",
        projections=1,
        policy_months=10,
        estimated_seconds=10.0,
        cold_compile_risk=False,
        requires_approval_by="none",
        basis="hand",
    )
    # soft = 10 * 2 = 20 s; hard = 10 * 3 + 600 cold-compile allowance = 630 s (G-8).
    assert timeouts(estimate, REQUESTER) == (20.0, 630.0)
    assert timeouts(estimate, REQUESTER.model_copy(update={"hard_timeout_seconds": 5.0})) == (
        20.0,
        5.0,
    )


# Estimator -----------------------------------------------------------------------------------


def test_estimate_formula() -> None:
    estimator = Estimator()
    # TERM: 0.8 + 1.882e-7 * 29 * 372 * 1 * 1 + 6 = 0.8 + 0.00203 + 6 = 6.802 s.
    term = estimator.estimate([shape()], REQUESTER)
    assert term.estimated_seconds == 6.802
    assert term.policy_months == 29 * 372 and term.projections == 1
    assert (term.compute_class, term.requires_approval_by) == ("light", "none")
    # UL, 1000 policies, 600 months, cold: 2.243 + 3.456e-6 * 600000 = 4.3166, + 6 = 10.3166;
    # the first run of a cold product also pays 294 s; the second does not.
    ul = shape(product="UNIT_LINKED", policies=1000, months=600)
    cold = estimator.estimate([ul, ul], REQUESTER, cold_products=["UNIT_LINKED"])
    assert cold.estimated_seconds == pytest.approx(10.3166 + 294.0 + 10.3166, abs=1e-3)
    assert cold.cold_compile_risk and cold.requires_approval_by == "reviewer"
    assert "294 s cold compile" in cold.basis


def test_refit_recovers_the_coefficients() -> None:
    estimator = Estimator()
    # Synthetic observations of t = 6 + 1.5 + 0*policies + 2e-6 * work.
    sizes = [(100, 120), (200, 360), (400, 240), (800, 600), (1600, 480), (50, 600)]
    observations = [
        Observation("TERM", p, m, 1, 0, PROCESS_SECONDS + 1.5 + 2e-6 * p * m) for p, m in sizes
    ]
    estimator.refit(observations[:4])  # fewer than 5: the seed stays
    assert estimator.for_product("TERM").c == 1.882e-7
    estimator.refit(observations)
    fitted = estimator.for_product("TERM")
    assert fitted.a == pytest.approx(1.5, abs=1e-6)
    assert fitted.c == pytest.approx(2e-6, rel=1e-6)
    assert fitted.b == pytest.approx(0.0, abs=1e-9)
    assert fitted.cold_seconds == 17.8 and "refitted on 6" in fitted.source
    custom = Estimator({"TERM": Coefficients(1.0, 0.0, 0.0, 0.0, "flat")})
    assert custom.seconds(shape(), cold=False) == PROCESS_SECONDS + 1.0


# Queue -----------------------------------------------------------------------------------------


def estimate() -> CostEstimate:
    return Estimator().estimate([shape()], REQUESTER)


def create(queue: JobQueue, spec: str = SPEC, state: str = "queued", user: str = "alice"):  # type: ignore[no-untyped-def]
    return queue.create(
        kind="run",
        spec_sha256=spec,
        state=state,
        user_id=user,
        role="requester",
        purpose="test",
        request={},
        estimate=estimate(),
        runs=[NewRun("run_0123456789abcdef", "run", {"label": "Run"})],
    )


def test_queue_is_idempotent_by_spec(tmp_path: Path) -> None:
    queue = JobQueue(tmp_path / "jobs.sqlite")
    job, created = create(queue)
    assert created and job.job_id == job_id_for(SPEC, 1) and job.attempt == 1
    again, created_again = create(queue)
    assert not created_again and again.job_id == job.job_id
    # A failed attempt does not block a retry: the retry is attempt 2 with its own id.
    queue.set_state(job.job_id, "failed", error="boom")
    retry, created_retry = create(queue)
    assert created_retry and retry.job_id == job_id_for(SPEC, 2) and retry.attempt == 2
    assert queue.latest_for_spec(SPEC) == retry
    assert [r.run_id for r in queue.runs(retry.job_id)] == ["run_0123456789abcdef"]


def test_queue_claims_only_queued_jobs_in_order(tmp_path: Path) -> None:
    queue = JobQueue(tmp_path / "jobs.sqlite")
    waiting, _ = create(queue, OTHER_SPEC, state="awaiting_approval")
    first, _ = create(queue, SPEC)
    claimed = queue.claim_next()
    assert claimed is not None and claimed.job_id == first.job_id
    assert claimed.state == "validating" and claimed.started_at is not None
    assert queue.claim_next() is None  # the waiting job never runs without approval
    assert queue.active_count("alice") == 1  # awaiting approval does not count (G-9)
    assert queue.release(waiting.job_id) and not queue.release(waiting.job_id)
    released = queue.claim_next()
    assert released is not None and released.job_id == waiting.job_id


def test_cancel_before_and_after_claim(tmp_path: Path) -> None:
    queue = JobQueue(tmp_path / "jobs.sqlite")
    queued, _ = create(queue, SPEC)
    cancelled = queue.request_cancel(queued.job_id)
    assert cancelled is not None and cancelled.state == "cancelled"
    assert [r.state for r in queue.runs(queued.job_id)] == ["cancelled"]
    running, _ = create(queue, OTHER_SPEC)
    assert queue.claim_next() is not None
    flagged = queue.request_cancel(running.job_id)
    # A claimed job is stopped by its worker; the flag is what the worker polls.
    assert flagged is not None and flagged.state == "validating" and flagged.cancel_requested


# Engine lock -----------------------------------------------------------------------------------


def test_engine_lock_is_exclusive(tmp_path: Path) -> None:
    path = tmp_path / "engine.lock"
    events: list[str] = []
    holding = threading.Event()

    def second() -> None:
        holding.wait(5)
        with engine_lock(path, acquired=lambda waited: events.append(f"second after {waited:.1f}")):
            events.append("second holds")

    thread = threading.Thread(target=second)
    thread.start()
    with engine_lock(path, acquired=lambda waited: events.append("first holds")):
        holding.set()
        time.sleep(1.5)
        events.append("first releases")
    thread.join(30)
    assert events[0] == "first holds" and events[1] == "first releases"
    assert events[2].startswith("second after") and events[3] == "second holds"
    assert float(events[2].split()[-1]) >= 1.0  # it waited for the first holder


def test_no_lock_path_runs_at_once() -> None:
    waited: list[float] = []
    with engine_lock(None, acquired=waited.append):
        pass
    assert waited == [0.0]
