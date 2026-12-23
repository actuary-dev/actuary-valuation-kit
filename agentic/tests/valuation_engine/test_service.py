"""valuation-engine as a service, without the engine (plan sections 6.1 and 8.5; P5, P6).

These tests use a fake engine build, a passing input gate and warm kernels, so nothing
projects. They cover run identity and deduplication, the approval gate (a job without a valid
token executes nothing), guardrail and capability refusals, and the plans of analyses of
change and shock ladders.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from langgraph.runtime import Runtime

from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway
from avk_agents.agents.fixtures.world import run_id as world_run_id
from avk_agents.agents.nodes import compute
from avk_agents.agents.state import AnalysisState, ComputeRequest
from avk_agents.agents.tools import ENGINE
from avk_agents.catalog.templates import TemplateRegistry
from avk_agents.config import Settings
from avk_agents.governance.answer_record import build_answer_record
from avk_agents.jobs import approvals, warmup
from avk_agents.jobs.limits import Limits
from avk_agents.jobs.worker import EngineWorker
from avk_agents.mcp_servers.valuation_engine.composite import (
    CompositeError,
    plan_aoc,
    plan_ladder,
)
from avk_agents.mcp_servers.valuation_engine.service import GateResult, ValuationEngineService
from avk_agents.mcp_servers.valuation_engine.spec_builder import materialise
from avk_agents.schemas.decisions import DecisionReceipt, DecisionView, RunStanding
from avk_agents.schemas.engine import (
    AocRequest,
    AocStep,
    CaseSpec,
    JobTicket,
    PolicyFilter,
    Predicate,
    RunSpec,
    ScenarioSpec,
    ShockLadderRequest,
    ShockSpec,
    ValidationReport,
)
from avk_agents.schemas.plan import ApprovalRecord
from avk_agents.schemas.provenance import canonical_json, sha256_hex
from avk_agents.schemas.tools import ToolError
from avk_agents.service import demo
from tests.agents import support

from .conftest import FAKE_BUILD, POLICIES, SEED, ServiceFactory, Templates

BUILD = FAKE_BUILD.wheel_sha256
COLD_ALLOWED = Limits().with_role("requester", allow_cold_compile=True)
TWO_CASES = (
    CaseSpec(name="interest up", shocks=(ShockSpec(risk="interest", additive=0.01),)),
    CaseSpec(name="lapse up", shocks=(ShockSpec(risk="lapse", multiplicative=1.1),)),
)
AOC_STEPS = (
    AocStep(name="Data roll-forward", switch_to_closing=("valuation_date_and_policy_data",)),
    AocStep(name="Economic", switch_to_closing=("economic",)),
    AocStep(name="Demographic", switch_to_closing=("demographic",)),
)


def opening(templates: Templates, product: str = "TERM", **changes: object) -> RunSpec:
    fields: dict[str, object] = {
        "template_id": templates.opening(product),
        "run_type": "Valuation",
        "product": product,
    }
    fields.update(changes)
    return RunSpec.model_validate(fields)


def ticket(result: JobTicket | ToolError) -> JobTicket:
    assert isinstance(result, JobTicket), result
    return result


def error(result: object) -> ToolError:
    assert isinstance(result, ToolError), result
    return result


# Run identity and deduplication (P6) ------------------------------------------------------------


def test_run_id_is_the_content_hash(
    demo_templates: Templates, make_service: ServiceFactory, settings: Settings
) -> None:
    service = make_service()
    run = service.builder.resolve(opening(demo_templates)).run
    assert run is not None
    # run_id = "run_" + sha256(canonical identity: what is computed, by which build)[:16]
    spec_sha = sha256_hex(canonical_json(run.identity(BUILD)))
    assert run.run_id(BUILD) == "run_" + spec_sha[:16]
    assert "template_id" not in run.identity(BUILD)
    assert run.run_id("d" * 64) != run.run_id(BUILD)  # another engine build, another run
    first = materialise(run, tmp := settings.home / "specs", BUILD)
    second = materialise(run, tmp, BUILD)
    assert first == second and first.path == tmp / first.run_id / "run.json"
    content = json.loads(first.path.read_bytes())
    assert content["Run_Type"] == "Valuation" and content["Products_to_run"] == ["TERM"]
    assert all(Path(v["Path"]).is_file() for v in content["Inputs"]["Replace"].values())
    # The same official run file under another slug is the same computation.
    book = demo_templates.home / "demo-books" / "TERM-40-209" / "opening.json"
    copy = TemplateRegistry(settings.templates).register_run_file(book, "term-copy")
    twin = service.builder.resolve(opening(demo_templates, template_id=copy.template_id)).run
    assert twin is not None and twin.run_id(BUILD) == run.run_id(BUILD)
    other = service.builder.resolve(opening(demo_templates, output_detail="aggregate")).run
    assert other is not None and other.run_id(BUILD) != run.run_id(BUILD)


def test_validate_and_estimate(demo_templates: Templates, make_service: ServiceFactory) -> None:
    service = make_service()
    report = service.validate_run_spec(opening(demo_templates))
    assert isinstance(report, ValidationReport)
    assert report.ok and report.agent_rule_violations == ()
    assert report.engine_checks == ("Run: Input preparation passed",)
    assert report.estimate is not None and report.estimate.compute_class == "light"
    estimate = service.estimate_cost(
        opening(demo_templates, run_type="Sensitivities", cases=TWO_CASES)
    )
    # 1 + 2 cases = 3 projections > 2: standard, the requester confirms.
    assert estimate.compute_class == "standard" and estimate.requires_approval_by == "requester"  # type: ignore[union-attr]


def test_light_runs_queue_and_deduplicate(
    demo_templates: Templates, make_service: ServiceFactory
) -> None:
    service = make_service()
    first = ticket(service.submit_run(opening(demo_templates), purpose="opening reserves"))
    assert first.state == "queued" and not first.deduplicated and first.kind == "run"
    # The ticket names the request digest a client approves (interfaces.md 5.2).
    payload = opening(demo_templates).model_dump(mode="json")
    assert first.spec_sha256 == approvals.request_digest("submit_run", payload)
    again = ticket(service.submit_run(opening(demo_templates), purpose="another purpose"))
    assert again.job_id == first.job_id and again.deduplicated
    assert again.run_ids == first.run_ids and again.spec_sha256 == first.spec_sha256
    # Another user submitting the same spec joins the same job, and may follow and list it; a
    # user who did not submit it may not.
    bob_service = make_service(user="bob")
    bob = ticket(bob_service.submit_run(opening(demo_templates), purpose="check"))
    assert bob.job_id == first.job_id
    assert bob_service.get_job(first.job_id).job_id == first.job_id  # type: ignore[union-attr]
    assert [job.job_id for job in bob_service.list_jobs()] == [first.job_id]
    carol = make_service(user="carol")
    assert carol.get_job(first.job_id).code == "not_found"  # type: ignore[union-attr]
    assert carol.list_jobs() == []


def _store_template_run(
    service: ValuationEngineService, submitted: JobTicket, *, legacy: bool
) -> None:
    (run_id,) = submitted.run_ids
    ref = DemoWorld().runs[world_run_id("term-valuation-opening")].ref
    folder = service.store.run_dir(run_id)
    folder.mkdir(parents=True)
    (folder / "run_ref.json").write_text(
        ref.model_copy(update={"run_id": run_id}).model_dump_json(), encoding="utf-8"
    )
    lineage: dict[str, object] = {"job_id": submitted.job_id}
    if not legacy:
        lineage.update(standing="research", decision_ids=[])
    (folder / "lineage.json").write_text(json.dumps(lineage), encoding="utf-8")
    service.queue.set_state(submitted.job_id, "completed")


def test_research_template_needs_designation_and_revocation_removes_it(
    demo_templates: Templates, make_service: ServiceFactory
) -> None:
    requester = make_service()
    reviewer = make_service(user="ruth", role="reviewer")
    spec = opening(demo_templates)
    submitted = ticket(requester.submit_run(spec, "Research"))
    _store_template_run(requester, submitted, legacy=False)
    (run_id,) = submitted.run_ids
    assert all(template.source_run_id is None for template in requester.list_templates("TERM"))
    assert requester.get_run_standing([run_id])[run_id].standing == "research"
    assert (
        error(
            requester.issue_approval(
                submitted.spec_sha256 or "", "approve", designate_official=True
            )
        ).code
        == "not_entitled"
    )
    approval = reviewer.issue_approval(
        submitted.spec_sha256 or "", "approve", designate_official=True
    )
    assert isinstance(approval, ApprovalRecord)
    compute, basis = approval.receipts
    assert basis.permission == "basis" and basis.linked == (compute.decision_id,)
    assert requester.get_run_standing([run_id])[run_id].standing == "official"
    assert run_id in {template.source_run_id for template in requester.list_templates("TERM")}
    assert reviewer.queue.claim_next() is None
    revoked = reviewer.revoke_decision(basis.decision_id)
    assert isinstance(revoked, DecisionReceipt)
    assert requester.get_run_standing([run_id]) == {
        run_id: RunStanding(standing="research", withdrawn=(basis.decision_id,))
    }
    assert reviewer.get_decision(basis.decision_id) == DecisionView(
        receipt=basis, revocations=(revoked,), problem="decision was revoked"
    )
    assert all(template.source_run_id is None for template in requester.list_templates("TERM"))


def test_approving_changed_parameters_does_not_make_the_run_official(
    demo_templates: Templates, make_service: ServiceFactory
) -> None:
    requester = make_service()
    reviewer = make_service(user="ruth", role="reviewer")
    spec = opening(demo_templates, parameter_overrides={"prudent_margin_lapse": 0.1})
    submitted = ticket(requester.submit_run(spec, "What if"))
    approval = reviewer.issue_approval(submitted.spec_sha256 or "", "approve")
    assert isinstance(approval, ApprovalRecord)
    _, basis = approval.receipts
    assert basis.permission == "basis" and not basis.designated
    allowed = ticket(requester.submit_run(spec, "What if", approval.approval_token))
    assert allowed.state == "queued"
    _store_template_run(requester, submitted, legacy=False)
    (run_id,) = submitted.run_ids
    assert requester.get_run_standing([run_id])[run_id].standing == "research"
    # The flag is signed: setting it in the stored receipt makes the receipt invalid.
    changed = basis.model_copy(update={"designated": True})
    with pytest.raises(ValueError, match="receipt is invalid"):
        reviewer.decisions.record(changed)


def test_a_receipt_signed_before_designations_were_marked_still_verifies(
    demo_templates: Templates, make_service: ServiceFactory
) -> None:
    requester = make_service()
    submitted = ticket(requester.submit_run(opening(demo_templates), "Research"))
    approval = make_service(user="ruth", role="reviewer").issue_approval(
        submitted.spec_sha256 or "", "approve"
    )
    assert isinstance(approval, ApprovalRecord)
    [receipt] = approval.receipts
    without = {"decision_id", "digest", "signature", "designated"}
    fields = receipt.model_dump(mode="json", exclude=without)
    assert receipt.digest == sha256_hex(canonical_json(fields))


def test_demo_designates_legacy_run_without_queueing_it(
    demo_templates: Templates, make_service: ServiceFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = make_service(user="demo-reviewer", role="reviewer")
    shutil.copytree(demo_templates.home / "demo-books", service.settings.home / "demo-books")
    ids: list[str] = []
    for kind, template_id in demo_templates.ids["TERM"].items():
        spec = opening(demo_templates, template_id=template_id)
        old = ticket(service.submit_run(spec, f"Old demo {kind}"))
        _store_template_run(service, old, legacy=True)
        ids.extend(old.run_ids)
    assert {s.standing for s in service.get_run_standing(ids).values()} == {"unrecorded"}
    identity = "a" * 64
    warmup.record_warm(service.settings, {"TERM": identity})

    def engine_forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("upgrading an old demo must reuse the existing runs and kernel")

    monkeypatch.setattr(demo, "ValuationEngineService", lambda *_: service)
    monkeypatch.setattr(warmup, "valuation_identity", lambda _: identity)
    monkeypatch.setattr(warmup, "warm_products", engine_forbidden)
    monkeypatch.setattr(EngineWorker, "run_pending", engine_forbidden)
    monkeypatch.setattr("avk_agents.catalog.templates.generate_demo", engine_forbidden)
    result = demo.init_demo(
        service.settings,
        policies=POLICIES,
        seed=SEED,
        products=("TERM",),
        saved=False,
        docs=False,
    )
    assert set(result["runs"].values()) == set(ids)
    assert {s.standing for s in service.get_run_standing(ids).values()} == {"official"}
    assert service.queue.claim_next() is None


# The approval gate (P5) -------------------------------------------------------------------------


def test_job_without_a_valid_token_executes_nothing(
    demo_templates: Templates, make_service: ServiceFactory, settings: Settings, tmp_path: Path
) -> None:
    marker = tmp_path / "child-started"
    service = make_service()
    spec = opening(demo_templates, run_type="Sensitivities", cases=TWO_CASES)
    waiting = ticket(service.submit_run(spec, purpose="two cases"))
    assert waiting.state == "awaiting_approval"
    assert waiting.estimate.requires_approval_by == "requester"
    status = service.get_job(waiting.job_id)
    assert status.state == "awaiting_approval" and status.stage == "awaiting approval"  # type: ignore[union-attr]
    worker = EngineWorker(
        settings,
        queue=service.queue,
        store=service.store,
        catalog=service.catalog,
        engine=FAKE_BUILD,
        limits=COLD_ALLOWED,
        child_command=lambda job, position: [
            sys.executable,
            "-c",
            f"open({str(marker)!r}, 'w').close()",
        ],
    )
    assert worker.run_pending() == 0
    assert not marker.exists() and not settings.engine_jobs.exists()
    # The requester confirms their own standard job; the token releases the same job.
    record = service.issue_approval(waiting.spec_sha256 or "", "approve")
    assert isinstance(record, ApprovalRecord) and record.approval_token
    released = ticket(
        service.submit_run(spec, purpose="two cases", approval_token=record.approval_token)
    )
    assert released.job_id == waiting.job_id and released.state == "queued"
    assert worker.run_pending() == 1 and marker.exists()
    # The stand-in child never submitted an engine job, so nothing was ingested.
    assert service.get_job(waiting.job_id).state == "failed"  # type: ignore[union-attr]
    assert not service.store.exists(waiting.run_ids[0])
    # The stored approval record keeps no token.
    job = service.queue.get(waiting.job_id)
    assert job is not None
    (stored,) = service.queue.approvals(job.spec_sha256)
    assert stored.request_sha256 == waiting.spec_sha256 and stored.requester == "alice"
    assert stored.record.approval_token is None and stored.record.decided_by == "alice"


def test_artefact_receipts_keep_the_reviewer_and_each_requester(
    demo_templates: Templates, make_service: ServiceFactory
) -> None:
    alice, bob = make_service(), make_service(user="bob")
    reviewer = make_service(user="ruth", role="reviewer")
    spec = opening(
        demo_templates,
        policy_filter=PolicyFilter(predicates=(Predicate(field="Gender", op="eq", values=("F",)),)),
    )
    first = ticket(alice.submit_cohort_rerun(spec, "research"))
    approval = reviewer.issue_approval(first.spec_sha256 or "", "approve")
    assert isinstance(approval, ApprovalRecord)
    assert (
        ticket(alice.submit_cohort_rerun(spec, "research", approval.approval_token)).state
        == "queued"
    )
    run = alice.queue.runs(first.job_id)[0]
    artefact = alice.artefacts.get(run.spec["artefacts"][0])
    assert artefact.approved_by == "ruth"
    (compute,) = approval.receipts
    assert compute.requester == "alice" and compute.role == "reviewer"
    assert compute.decided_at == approval.decided_at
    assert compute.scope.artefacts == {artefact.artefact_id: artefact.sha256}
    assert not artefact.basis_approved
    assert reviewer.get_decision(compute.decision_id) == DecisionView(receipt=compute)
    job = alice.queue.get(first.job_id)
    assert job is not None
    assert alice.queue.approvals(job.spec_sha256)[0].record.receipts == (compute,)
    assert alice.artefacts.approvals(artefact.artefact_id) == (compute,)
    assert error(bob.get_decision(compute.decision_id)).code == "not_found"

    assert ticket(bob.submit_cohort_rerun(spec, "research")).job_id == first.job_id
    second = reviewer.issue_approval(first.spec_sha256 or "", "approve", requester="bob")
    assert isinstance(second, ApprovalRecord) and second.requester == "bob"
    assert ticket(bob.submit_cohort_rerun(spec, "research", second.approval_token)).deduplicated
    assert set(alice.artefacts.get(artefact.artefact_id).decision_ids) == {
        approval.decision_id,
        second.decision_id,
    }
    assert [decision_id for decision_id, _ in alice.decisions.used(first.job_id)] == [
        compute.decision_id,
    ]


def test_revocation_prevents_dispatch(
    demo_templates: Templates, make_service: ServiceFactory, settings: Settings
) -> None:
    service = make_service()
    reviewer = make_service(user="ruth", role="reviewer")
    spec = opening(demo_templates, run_type="Sensitivities", cases=TWO_CASES)
    pending = ticket(service.submit_run(spec, "research"))
    approval = reviewer.issue_approval(pending.spec_sha256 or "", "approve")
    assert isinstance(approval, ApprovalRecord)
    assert ticket(service.submit_run(spec, "research", approval.approval_token)).state == "queued"
    receipt = reviewer.revoke_decision(approval.decision_id or "", note="Withdraw compute")
    assert not isinstance(receipt, ToolError)

    def forbidden_child(job: str, position: int) -> list[str]:
        pytest.fail("a revoked decision started a child")

    worker = EngineWorker(
        settings,
        queue=service.queue,
        store=service.store,
        catalog=service.catalog,
        engine=FAKE_BUILD,
        child_command=forbidden_child,
    )
    assert worker.run_pending() == 1
    job = service.queue.get(pending.job_id)
    assert job is not None and job.state == "cancelled" and "revoked" in (job.error or "")


def test_graph_and_artefact_keep_the_linked_override_receipts(
    demo_templates: Templates,
    make_service: ServiceFactory,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = make_service()
    reviewer = make_service(user="ruth", role="reviewer")
    spec = opening(demo_templates, parameter_overrides={"prudent_margin_lapse": 0.1})
    waiting = ticket(service.submit_run(spec, "Review a parameter override"))
    assert waiting.state == "awaiting_approval"

    class EngineGateway(WorldGateway):
        async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any:
            if (server, tool) == (ENGINE, "issue_approval"):
                return reviewer.issue_approval(**arguments)
            if (server, tool) == (ENGINE, "submit_run"):
                return service.submit_run(
                    RunSpec.model_validate(arguments["spec"]),
                    arguments["purpose"],
                    arguments["approval_token"],
                )
            return await super().call(server, tool, arguments)

    request = ComputeRequest(
        request_id="override",
        task_id="t1",
        agent="sensitivity",
        tool="submit_run",
        request=spec.model_dump(mode="json"),
        purpose="Review a parameter override",
        spec_sha256=waiting.spec_sha256,
        estimate=waiting.estimate,
        requires_approval_by="reviewer",
        override=True,
    )
    state: AnalysisState = {
        "thread_id": "override",
        "user": {"user_id": "alice"},
        "compute": {request.request_id: request},
        "pending": {
            "kind": "approve_override",
            "required_role": "reviewer",
            "payload": {"request_id": request.request_id},
        },
    }
    monkeypatch.setattr(
        compute,
        "interrupt",
        lambda _: {
            "decision": "approve",
            "user": {"user_id": "ruth", "role": "reviewer"},
        },
    )
    rt = support.runtime(tmp_path, EngineGateway(DemoWorld()))
    result = asyncio.run(compute.await_approval(state, Runtime(context=rt)))
    assert result["compute"][request.request_id].job_state == "queued"
    answer = build_answer_record(
        thread_id="override",
        question="Review the basis",
        user_id="alice",
        approvals=result["approvals"],
        status="insufficient_evidence",
    )
    (approval,) = answer.approvals
    compute_receipt, basis = approval.receipts
    assert approval.approval_token is None
    assert approval.interrupt == "approve_override"
    assert approval.decided_by == "ruth" and approval.requester == "alice"
    assert approval.decided_at == compute_receipt.decided_at == basis.decided_at
    assert compute_receipt.permission == "compute" and basis.permission == "basis"
    assert basis.linked == (compute_receipt.decision_id,)
    assert reviewer.get_decision(basis.decision_id) == DecisionView(receipt=basis)
    (artefact_id,) = compute_receipt.scope.artefacts
    assert service.artefacts.get(artefact_id).basis_approved
    assert {receipt.digest for receipt in service.artefacts.approvals(artefact_id)} == {
        compute_receipt.digest,
        basis.digest,
    }


def test_heavy_jobs_need_a_reviewers_token(
    demo_templates: Templates, make_service: ServiceFactory, settings: Settings
) -> None:
    def cold(products: object) -> list[str]:
        return ["TERM"]

    alice = make_service(cold=cold, limits=COLD_ALLOWED)
    spec = opening(demo_templates)
    waiting = ticket(alice.submit_run(spec, purpose="cold kernel"))
    sha = waiting.spec_sha256 or ""  # the request digest (interfaces.md 5.2)
    parked = alice.queue.get(waiting.job_id)
    assert parked is not None
    job_spec = parked.spec_sha256  # what a token binds: the resolved computation
    assert waiting.state == "awaiting_approval"
    assert (
        waiting.estimate.requires_approval_by == "reviewer" and waiting.estimate.cold_compile_risk
    )
    assert error(alice.issue_approval(sha, "approve")).code == "not_entitled"
    assert error(make_service(user="vic", role="viewer").issue_approval(sha, "approve")).code == (
        "not_entitled"
    )
    reviewer = make_service(user="bob", role="reviewer", cold=cold)
    record = reviewer.issue_approval(sha, "approve", note="out of hours")
    assert isinstance(record, ApprovalRecord) and record.approval_token
    assert record.decided_by == "bob" and record.role == "reviewer"
    assert [receipt.permission for receipt in record.receipts] == ["compute"]
    assert alice.queue.approvals(job_spec)[0].requester == "alice"

    def resubmit(service: ValuationEngineService, token: str | None) -> str:
        return ticket(service.submit_run(spec, purpose="cold kernel", approval_token=token)).state

    # Every wrong token leaves the job waiting; nothing is queued.
    mallory = make_service(user="mallory", cold=cold, limits=COLD_ALLOWED)
    assert resubmit(mallory, record.approval_token) == "awaiting_approval"  # another user
    other_spec = approvals.sign(
        settings,
        spec_sha256="e" * 64,
        user_id="alice",
        role="reviewer",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    assert resubmit(alice, other_spec) == "awaiting_approval"  # another spec
    expired = approvals.sign(
        settings,
        spec_sha256=job_spec,
        user_id="alice",
        role="reviewer",
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    assert resubmit(alice, expired) == "awaiting_approval"  # expired
    too_low = approvals.sign(
        settings,
        spec_sha256=job_spec,
        user_id="alice",
        role="requester",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    assert resubmit(alice, too_low) == "awaiting_approval"  # role too low
    head, mac = record.approval_token.split(".")
    assert resubmit(alice, f"{head}.{mac[::-1]}") == "awaiting_approval"  # tampered
    assert alice.queue.claim_next() is None
    assert resubmit(alice, record.approval_token) == "queued"


def test_rejection_cancels_the_waiting_job(
    demo_templates: Templates, make_service: ServiceFactory
) -> None:
    service = make_service()
    spec = opening(demo_templates, run_type="Sensitivities", cases=TWO_CASES)
    waiting = ticket(service.submit_run(spec, purpose="two cases"))
    record = make_service(user="bob", role="reviewer").issue_approval(
        waiting.spec_sha256 or "", "reject", note="not needed"
    )
    assert isinstance(record, ApprovalRecord) and record.approval_token is None
    status = service.get_job(waiting.job_id)
    assert status.state == "cancelled" and status.error == "rejected by bob"  # type: ignore[union-attr]
    # A rejected spec may be submitted again: a new attempt, waiting again.
    retry = ticket(service.submit_run(spec, purpose="two cases, again"))
    assert retry.job_id != waiting.job_id and retry.state == "awaiting_approval"


# Refusals ------------------------------------------------------------------------------------


def test_entitlement_and_roles(demo_templates: Templates, make_service: ServiceFactory) -> None:
    viewer = make_service(user="vic", role="viewer")
    assert error(viewer.submit_run(opening(demo_templates), purpose="x")).code == "not_entitled"
    ul_only = make_service(products=("UNIT_LINKED",))
    refused = error(ul_only.submit_run(opening(demo_templates), purpose="x"))
    assert refused.code == "not_entitled" and "G-11" in refused.message
    assert all("TERM" not in t.products for t in ul_only.list_templates())
    blank = error(make_service().submit_run(opening(demo_templates), purpose="  "))
    assert blank.code == "invalid_argument"


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"run_type": "StressCapital"}, "capability"),
        ({"stress_set_id": "solvency_ii_term@pkg"}, "capability"),
        ({"scenarios": ScenarioSpec(source="generator", paths=10)}, "capability"),
        ({"assumption_set_id": "basis-2025@1"}, "capability"),
        ({"diagnostics": True}, "capability"),
        ({"template_id": "term-unknown@1"}, "not_found"),
        ({"replacements": {"interest_rates": "art_0123456789abcdef"}}, "not_found"),
        ({"run_type": "Sensitivities"}, "invalid_argument"),
    ],
)
def test_specs_the_server_refuses(
    demo_templates: Templates, make_service: ServiceFactory, changes: dict[str, object], code: str
) -> None:
    service = make_service()
    refused = error(service.submit_run(opening(demo_templates, "TERM", **changes), purpose="x"))
    assert refused.code == code, refused.message
    assert refused.tool == "valuation-engine/submit_run@1.0.0"
    assert service.queue.list_jobs() == []


def test_unit_linked_cases_are_a_capability_error(
    demo_templates: Templates, make_service: ServiceFactory
) -> None:
    service = make_service()
    spec = opening(demo_templates, "UNIT_LINKED", run_type="Sensitivities", cases=TWO_CASES[:1])
    refused = error(service.submit_run(spec, purpose="x"))
    assert refused.code == "capability" and "G2" in refused.message
    ladder = ShockLadderRequest(
        base=opening(demo_templates, "UNIT_LINKED"),
        risk="lapse",
        magnitudes=(1.1,),
        mode="multiplicative",
    )
    assert error(service.submit_shock_ladder(ladder, purpose="x")).code == "capability"


def test_guardrails(demo_templates: Templates, make_service: ServiceFactory) -> None:
    service = make_service()
    # G-2: 1 + 26 cases = 27 projections > 26 (RunSpec itself allows at most 25 cases, so the
    # job limit is lowered here to show the check).
    tight = make_service(limits=Limits().with_role("requester", max_projections=2))
    refused = error(
        tight.submit_run(opening(demo_templates, run_type="Sensitivities", cases=TWO_CASES), "x")
    )
    assert refused.code == "guardrail" and refused.message.startswith("G-2")
    # G-9: at most 2 queued or running jobs per user; the third is refused, retryable.
    ticket(service.submit_run(opening(demo_templates), purpose="one"))
    ticket(service.submit_run(opening(demo_templates, output_detail="aggregate"), purpose="two"))
    third = error(service.submit_run(opening(demo_templates, "UNIT_LINKED"), purpose="three"))
    assert third.code == "guardrail" and third.retryable and "G-9" in third.message
    # The cohort tool needs a filter.
    assert error(service.submit_cohort_rerun(opening(demo_templates), purpose="x")).code == (
        "invalid_argument"
    )


def test_engine_messages_pass_through_pseudonymised(
    demo_templates: Templates, make_service: ServiceFactory, settings: Settings
) -> None:
    def refusing(config: Path) -> GateResult:
        return GateResult(
            False,
            ("policies_term row 4 (Policy Number DEMO17): Age at Policy Start is below 18",),
            "engine_input",
        )

    service = make_service(gate=refusing)
    refused = error(service.submit_run(opening(demo_templates), purpose="x"))
    assert refused.code == "engine_input"
    assert "DEMO17" not in refused.message and "pn_" in refused.message
    assert "Age at Policy Start is below 18" in refused.message
    report = service.validate_run_spec(opening(demo_templates))
    assert not report.ok and all("DEMO17" not in check for check in report.engine_checks)


def test_jobs_are_private_to_their_owner(
    demo_templates: Templates, make_service: ServiceFactory
) -> None:
    alice = make_service()
    job = ticket(alice.submit_run(opening(demo_templates), purpose="mine"))
    assert error(make_service(user="mallory").get_job(job.job_id)).code == "not_found"
    assert error(make_service(user="mallory").cancel_job(job.job_id)).code == "not_found"
    assert make_service(user="bob", role="reviewer").get_job(job.job_id).state == "queued"  # type: ignore[union-attr]
    cancelled = alice.cancel_job(job.job_id)
    assert cancelled.state == "cancelled"  # type: ignore[union-attr]
    assert [s.job_id for s in alice.list_jobs()] == [job.job_id]
    assert make_service(user="mallory").list_jobs() == []


# Cohorts, analyses of change and ladders, planned -----------------------------------------------


def test_cohort_rerun_is_a_derived_run(
    demo_templates: Templates, make_service: ServiceFactory
) -> None:
    service = make_service()
    cohort = PolicyFilter(predicates=(Predicate(field="Gender", op="eq", values=("F",)),))
    spec = opening(demo_templates, policy_filter=cohort)
    run = service.builder.resolve(spec).run
    assert run is not None and run.derived and len(run.artefacts) == 1
    tape = service.artefacts.get(run.artefacts[0])
    assert tape.kind == "policy_tape" and tape.logical_name == "policies_term"
    assert run.policies == tape.rows and 0 < tape.rows < 40
    waiting = ticket(service.submit_cohort_rerun(spec, purpose="female lives"))
    # Derived inputs make the job standard: the requester confirms the cohort.
    assert waiting.kind == "cohort" and waiting.state == "awaiting_approval"
    record = service.issue_approval(waiting.spec_sha256 or "", "approve")
    assert isinstance(record, ApprovalRecord)
    queued = ticket(
        service.submit_cohort_rerun(
            spec, purpose="female lives", approval_token=record.approval_token
        )
    )
    assert queued.state == "queued"
    # G-5: the approved job approved the digest of the cohort tape it reads.
    assert service.artefacts.get(tape.artefact_id).approval == "approved"
    bad = PolicyFilter(predicates=(Predicate(field="Shoe Size", op="eq", values=(9,)),))
    refused = error(service.submit_cohort_rerun(opening(demo_templates, policy_filter=bad), "x"))
    assert "Shoe Size" in refused.message


def test_native_aoc_plan(demo_templates: Templates, make_service: ServiceFactory) -> None:
    service = make_service()
    request = AocRequest(
        opening_template_id=demo_templates.opening("TERM"),
        closing_template_id=demo_templates.closing("TERM"),
        steps=AOC_STEPS,
    )
    plan = plan_aoc(service.builder, request)
    assert [p.role for p in plan.runs] == ["official_opening", "official_closing", "chain"]
    chain = plan.runs[2].run
    # Steps S0..S3; S3 is the Base of the closing run, so the chain carries cases S0..S2.
    assert chain.run_type == "Sensitivities" and [c.name for c in chain.cases] == ["S0", "S1", "S2"]
    s0, s1, s2 = chain.cases
    # S0 still reads the opening tape and curve and the opening date; S1 has the closing data.
    assert s0.valuation_date is not None and s1.valuation_date is None
    assert set(s0.inputs) == {"policies_term", "interest_rates", "lapse_rates_term"}
    assert set(s1.inputs) == {"interest_rates", "lapse_rates_term"}
    assert set(s2.inputs) == {"lapse_rates_term"}
    steps = plan.runs[2].meta["steps"]
    assert [s["case"] for s in steps] == ["S0", "S1", "S2", "Base"]
    assert plan.request["mechanism"] == "native_cases"
    missing = AocRequest(
        opening_template_id=request.opening_template_id,
        closing_template_id=request.closing_template_id,
        steps=AOC_STEPS[:2],
    )
    with pytest.raises(CompositeError, match="demographic"):
        plan_aoc(service.builder, missing)
    waiting = ticket(service.submit_aoc(request, purpose="H1 movement"))
    assert waiting.kind == "aoc" and waiting.state == "awaiting_approval"
    assert len(waiting.run_ids) == 3


def test_chained_aoc_plan(demo_templates: Templates, make_service: ServiceFactory) -> None:
    service = make_service()
    request = AocRequest(
        opening_template_id=demo_templates.opening("UNIT_LINKED"),
        closing_template_id=demo_templates.closing("UNIT_LINKED"),
        steps=AOC_STEPS,
    )
    plan = plan_aoc(service.builder, request)
    roles = [p.role for p in plan.runs]
    assert roles == ["official_opening", "official_closing", "step", "step", "step", "step"]
    ids = [p.run.run_id(BUILD) for p in plan.runs]
    # The last step switches every group: it is the official closing computation (one run).
    assert ids[-1] == ids[1]
    # S0 reads every opening table at the opening date: the official opening computation.
    assert ids[2] == ids[0]
    assert len(set(ids)) == 4
    assert plan.runs[3].run.valuation_date == plan.runs[1].run.valuation_date
    assert plan.request["mechanism"] == "chained_valuations"


def test_ladder_plans(demo_templates: Templates, make_service: ServiceFactory) -> None:
    service = make_service()
    native = plan_ladder(
        service.builder,
        ShockLadderRequest(base=opening(demo_templates), risk="interest", magnitudes=(0.01, -0.01)),
    )
    (run,) = native.runs
    assert run.run.run_type == "Sensitivities"
    assert [c.name for c in run.run.cases] == ["interest down 0.01", "interest up 0.01"]
    derived = plan_ladder(
        service.builder,
        ShockLadderRequest(
            base=opening(demo_templates, "UNIT_LINKED"), risk="interest", magnitudes=(0.01,)
        ),
    )
    base, point = derived.runs
    assert (base.role, point.role) == ("ladder_base", "ladder_point")
    artefact = service.artefacts.get(point.meta["point"]["artefact_id"])
    assert artefact.kind == "curve" and artefact.parameters == {
        "additive": 0.01,
        "multiplicative": 1.0,
    }
    assert point.run.inputs["interest_rates"].sha256 == artefact.sha256
    assert derived.request["mechanism"] == "derived_curve_valuations"
    with pytest.raises(CompositeError, match="G-4"):
        plan_ladder(
            service.builder,
            ShockLadderRequest(
                base=opening(demo_templates, "UNIT_LINKED"), risk="interest", magnitudes=(0.5,)
            ),
        )
