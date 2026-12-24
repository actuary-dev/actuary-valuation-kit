"""valuation-engine tools as a plain service (interfaces.md section 4.2; plan 6.0, 6.1, 8.5).

The only component that executes AVK. Every submit tool follows one path (`_submit`):

1. resolve the request into runs (`spec_builder`, `composite`) and materialise each run file
   deterministically; the run id is the content hash of what the engine computes (P6);
2. check the agent rules: capability matrix (G2, G6), guardrails G-1 to G-11 for the caller's
   role, registered artefacts (G-5);
3. run the engine's own input gate (`avk.api.check`) on every run file, projecting nothing;
4. estimate the cost and the approval it needs (G-3);
5. deduplicate: a spec whose job is waiting, running or done returns that job, and a job whose
   runs are all stored completes at once;
6. when approval is required and the token is missing or invalid (wrong spec, wrong user, wrong
   role, expired, tampered), the job is recorded as `awaiting_approval` and **nothing
   executes** (P5); a valid token queues it for the worker (`jobs.worker`).

Expected failures are returned as `ToolError`, never raised. Engine ConfigError and InputError
messages pass through unchanged except that policy numbers are pseudonymised (R9).
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

from avk.api import AvkError, ConfigError, InputError, column_label
from avk.api import check as engine_check

from avk_agents.analytics import attribution as _attribution  # noqa: F401  (registers analytics)
from avk_agents.analytics.attribution import rank_drivers
from avk_agents.analytics.evidence import derive
from avk_agents.analytics.parity_bridge import reproduces
from avk_agents.catalog.duckdb_catalog import CatalogError
from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.object_store import is_run_id
from avk_agents.catalog.run_specs import RunSpecError
from avk_agents.catalog.run_store import RunStoreError
from avk_agents.catalog.standing import run_standing
from avk_agents.catalog.stores import (
    open_artefact_store,
    open_catalog,
    open_run_store,
    open_spec_store,
)
from avk_agents.catalog.templates import TemplateRegistry
from avk_agents.config import Settings
from avk_agents.governance.pseudonymise import pseudonymise
from avk_agents.jobs import approvals, warmup
from avk_agents.jobs.decisions import DecisionBook, basis_changed
from avk_agents.jobs.engine_identity import current_engine_build
from avk_agents.jobs.estimator import Estimator, Observation
from avk_agents.jobs.limits import (
    Limits,
    RunShape,
    entitlement_violations,
    job_violations,
)
from avk_agents.jobs.queue import TERMINAL, JobQueue, JobRow, NewRun, StoredApproval, open_queue
from avk_agents.schemas.decisions import (
    DecisionReceipt,
    DecisionScope,
    DecisionView,
    RunStanding,
)
from avk_agents.schemas.engine import (
    AocMeasureResult,
    AocRequest,
    AocResult,
    CapabilityMatrix,
    CostEstimate,
    JobStatus,
    JobTicket,
    LadderPoint,
    LadderResult,
    ReproductionCheck,
    RunSpec,
    ShockLadderRequest,
    StepRun,
    TelescopingCheck,
    ValidationReport,
)
from avk_agents.schemas.plan import ApprovalRecord
from avk_agents.schemas.provenance import (
    EvidenceItem,
    Provenance,
    RunRef,
    SavedRunRef,
    canonical_json,
    result_sha256,
    seal,
    sha256_hex,
    unsealed_id,
)
from avk_agents.schemas.tools import AnalyticResult, ErrorCode, Principal, TemplateRef, ToolError

from . import capabilities as capability_matrix
from .capabilities import aoc_config
from .composite import CompositeError, Plan, PlannedRun, plan_aoc, plan_ladder
from .evidence import (
    EvidenceCache,
    EvidenceError,
    aggregate_table,
    column_evidence,
    seriatim_table,
    tool_name,
)
from .spec_builder import Materialised, ResolvedRun, SpecBuilder, materialise

MAX_WAIT_SECONDS = 25


@dataclass(frozen=True)
class GateResult:
    ok: bool
    messages: tuple[str, ...]
    code: ErrorCode | None = None


def engine_gate(config: Path) -> GateResult:
    """The engine's complete input gate on one run file (`avk.api.check`), no projection."""
    try:
        report = engine_check(config)
    except InputError as error:
        return GateResult(False, (str(error),), "engine_input")
    except ConfigError as error:
        return GateResult(False, (str(error),), "engine_config")
    except (AvkError, ValueError) as error:
        return GateResult(False, (str(error),), "engine_config")
    summaries = tuple(getattr(report, "product_summaries", ()) or ())
    return GateResult(True, ("Input preparation passed", *summaries, *report.notes))


@dataclass
class Assessment:
    materialised: list[Materialised]
    engine_checks: list[str]
    engine_code: ErrorCode | None
    violations: list[str]
    estimate: CostEstimate
    spec_sha256: str
    shapes: list[RunShape] = field(default_factory=list)


def _error_code(violations: Sequence[str], engine_code: ErrorCode | None) -> ErrorCode:
    joined = " ".join(violations)
    if "G-11" in joined or "may not submit" in joined:
        return "not_entitled"
    if "capability" in joined:
        return "capability"
    if "template" in joined or "unknown artefact" in joined:
        return "not_found"
    if "G-" in joined:
        return "guardrail"
    if engine_code is not None:
        return engine_code
    return "invalid_argument"


class ValuationEngineService:
    """The tools of `valuation-engine`. Constructor `(settings, principal)` plus collaborators."""

    def __init__(
        self,
        settings: Settings,
        principal: Principal | None = None,
        *,
        engine: EngineBuild | None = None,
        limits: Limits | None = None,
        estimator: Estimator | None = None,
        gate: Callable[[Path], GateResult] | None = None,
        cold_products: Callable[[Iterable[str]], list[str]] | None = None,
        queue: JobQueue | None = None,
        enforce_run_entitlements: bool = False,
    ) -> None:
        self.settings = settings.ensure()
        self.principal = principal or settings.principal
        # HTTP deployments (WP19): the principal comes from a token, so jobs are also filtered by
        # product, and runs and jobs are withheld from a caller restricted to legal entities.
        self.enforce_run_entitlements = enforce_run_entitlements
        self._engine = engine
        self.limits = limits or Limits.from_settings(settings)
        self.estimator = estimator or Estimator()
        self.gate = gate or engine_gate
        self.cold_products = cold_products or (
            lambda products: warmup.cold_products(self.settings, products)
        )
        # WP22: with object storage these mirror the bucket (catalog.stores); else the workspace.
        self.store = open_run_store(settings)
        self.catalog = open_catalog(settings, self.store)
        self.templates = TemplateRegistry(settings.templates)
        self.artefacts = open_artefact_store(settings)
        self.capability_matrix: CapabilityMatrix = capability_matrix.load()
        self.builder = SpecBuilder(self.templates, self.artefacts, self.capability_matrix)
        self.queue = queue or open_queue(settings)
        self.decisions = DecisionBook(self.queue, settings)
        self.evidence = EvidenceCache(settings.home / "engine-evidence.sqlite")
        self.specs = settings.home / "run-specs"
        self.spec_store = open_spec_store(settings)  # WP22: run files stored with the runs

    # Collaborators --------------------------------------------------------------------------

    @property
    def engine(self) -> EngineBuild:
        if self._engine is None:
            self._engine = current_engine_build(self.settings)
        return self._engine

    def _error(
        self,
        tool: str,
        code: ErrorCode,
        message: str,
        remediation: str | None = None,
        retryable: bool = False,
    ) -> ToolError:
        return ToolError(
            code=code,
            message=pseudonymise(message, self.settings),
            remediation=remediation,
            retryable=retryable,
            tool=tool_name(tool),
        )

    # Read-only tools ---------------------------------------------------------------------------

    def describe_capabilities(self) -> CapabilityMatrix:
        """The capability matrix: run types, native cases, shocks, bases and steps per product."""
        return self.capability_matrix

    def list_templates(self, product: str | None = None) -> list[TemplateRef]:
        """Name stored official and legacy template runs as sources."""
        refs = []
        for record in self.templates.records(product):
            entitled = (self.principal.may_see(p) for p in record.products)
            if not (all(entitled) if self.enforce_run_entitlements else any(entitled)):
                continue
            source = None
            if len(record.products) == 1 and record.counterfactual_of is None:
                resolution = self.builder.resolve(
                    RunSpec(
                        template_id=record.template_id,
                        run_type="Valuation",
                        product=record.products[0],
                    )
                )
                if resolution.run is not None and (
                    not self.enforce_run_entitlements or self.principal.legal_entities is None
                ):
                    run_id = resolution.run.run_id(self.engine.wheel_sha256)
                    if (
                        self.store.exists(run_id)
                        and run_standing(self.store, self.decisions, run_id) != "research"
                    ):
                        source = run_id
            refs.append(record.ref(source))
        return refs

    def validate_run_spec(self, spec: RunSpec) -> ValidationReport:
        """Agent rules, materialisation, the engine's input gate and the cost estimate; runs
        no projection."""
        resolution = self.builder.resolve(spec, self.principal)
        violations = [*entitlement_violations(self.principal, spec.product)]
        violations += resolution.violations
        if resolution.run is None:
            return ValidationReport(
                ok=False,
                engine_checks=(),
                agent_rule_violations=tuple(violations),
                resolved_config_sha256=None,
                estimate=None,
            )
        plan = Plan(kind="run", runs=[PlannedRun(resolution.run, "run", "Run")], request={})
        plan.unapproved_artefacts = list(resolution.unapproved_artefacts)
        assessment = self._assess(plan)
        violations += assessment.violations
        return ValidationReport(
            ok=not violations and assessment.engine_code is None,
            engine_checks=tuple(assessment.engine_checks),
            agent_rule_violations=tuple(violations),
            resolved_config_sha256=assessment.materialised[0].config_sha256,
            estimate=assessment.estimate,
        )

    def estimate_cost(self, spec: RunSpec) -> CostEstimate | ToolError:
        """Fitted run-time estimate, compute class, approval required and cold-compile risk."""
        resolution = self.builder.resolve(spec, self.principal)
        if resolution.run is None:
            return self._error(
                "estimate_cost",
                _error_code(resolution.violations, None),
                "; ".join(resolution.violations),
            )
        shapes = [self._shape(resolution.run)]
        cold = self.cold_products([spec.product])
        return self.estimator.estimate(
            shapes,
            self.limits.for_role(self.principal.role),
            cold_products=cold,
            needs_reviewer=resolution.run.needs_reviewer,
        )

    # Submission --------------------------------------------------------------------------------

    def submit_run(
        self, spec: RunSpec, purpose: str, approval_token: str | None = None
    ) -> JobTicket | ToolError:
        """Validate, deduplicate and queue one run; `awaiting_approval` without a valid token."""
        return self._submit_spec("submit_run", "run", spec, purpose, approval_token)

    def submit_cohort_rerun(
        self, spec: RunSpec, purpose: str, approval_token: str | None = None
    ) -> JobTicket | ToolError:
        """`submit_run` with a mandatory policy filter; the cohort tape is a derived artefact."""
        if spec.policy_filter is None:
            return self._error(
                "submit_cohort_rerun",
                "invalid_argument",
                "a cohort rerun needs a policy_filter",
                remediation="add policy_filter predicates on policy-table fields",
            )
        return self._submit_spec("submit_cohort_rerun", "cohort", spec, purpose, approval_token)

    def submit_shock_ladder(
        self, request: ShockLadderRequest, purpose: str, approval_token: str | None = None
    ) -> JobTicket | ToolError:
        """A shock ladder: one Sensitivities run (native cases) or derived-curve Valuations."""
        try:
            entitled = entitlement_violations(self.principal, request.base.product)
            if entitled:
                return self._error("submit_shock_ladder", "not_entitled", "; ".join(entitled))
            plan = plan_ladder(self.builder, request)
        except CompositeError as error:
            return self._error("submit_shock_ladder", error.code, str(error))  # type: ignore[arg-type]
        digest = approvals.request_digest("submit_shock_ladder", request.model_dump(mode="json"))
        return self._submit("submit_shock_ladder", plan, purpose, approval_token, digest)

    def submit_aoc(
        self, request: AocRequest, purpose: str, approval_token: str | None = None
    ) -> JobTicket | ToolError:
        """The chained analysis of change between an opening and a closing template."""
        try:
            plan = plan_aoc(self.builder, request)
        except CompositeError as error:
            return self._error("submit_aoc", error.code, str(error))  # type: ignore[arg-type]
        entitled = entitlement_violations(self.principal, plan.runs[0].run.product)
        if entitled:
            return self._error("submit_aoc", "not_entitled", "; ".join(entitled))
        digest = approvals.request_digest("submit_aoc", request.model_dump(mode="json"))
        return self._submit("submit_aoc", plan, purpose, approval_token, digest)

    def _submit_spec(
        self, tool: str, kind: str, spec: RunSpec, purpose: str, token: str | None
    ) -> JobTicket | ToolError:
        resolution = self.builder.resolve(spec, self.principal)
        violations = [*entitlement_violations(self.principal, spec.product)]
        violations += resolution.violations
        if resolution.run is None or violations:
            return self._error(
                tool,
                _error_code(violations, None),
                "; ".join(violations),
                remediation="call validate_run_spec for the full report",
            )
        plan = Plan(
            kind=kind,
            runs=[PlannedRun(resolution.run, "run", "Run")],
            request=spec.model_dump(mode="json"),
            unapproved_artefacts=list(resolution.unapproved_artefacts),
        )
        digest = approvals.request_digest(tool, spec.model_dump(mode="json"))
        return self._submit(tool, plan, purpose, token, digest)

    def _shape(self, run: ResolvedRun) -> RunShape:
        return RunShape(
            product=run.product,
            policies=run.policies,
            months=run.months,
            cases=len(run.cases),
            derived_inputs=run.derived,
            output_detail=run.output_detail,
        )

    def _assess(self, plan: Plan) -> Assessment:
        build = self.engine.wheel_sha256
        materialised = [materialise(p.run, self.specs, build) for p in plan.runs]
        unique: dict[str, tuple[PlannedRun, Materialised]] = {}
        for planned, made in zip(plan.runs, materialised, strict=True):
            unique.setdefault(made.run_id, (planned, made))
        violations: list[str] = []
        checks: list[str] = []
        code: ErrorCode | None = None
        for made in materialised:
            try:
                self.spec_store.publish(made.run_id, made.path)
            except RunSpecError as error:
                violations.append(str(error))
            except OSError as error:
                violations.append(f"the run file could not be stored: {type(error).__name__}")
        for run_id, (planned, made) in unique.items():
            if self.store.exists(run_id):
                checks.append(f"{planned.label}: stored run {run_id} (no check needed)")
                continue
            gate = self.gate(made.path)
            checks.extend(
                f"{planned.label}: {pseudonymise(m, self.settings)}" for m in gate.messages
            )
            if not gate.ok and code is None:
                code = gate.code or "engine_config"
        role = self.limits.for_role(self.principal.role)
        pending = [
            planned for run_id, (planned, _) in unique.items() if not self.store.exists(run_id)
        ]
        shapes = [self._shape(p.run) for p in pending]
        violations += job_violations(shapes, role)
        products = sorted({p.run.product for p in pending})
        cold = self.cold_products(products) if products else []
        refusal = (
            warmup.refusal(self.settings, cold, allow_cold_compile=role.allow_cold_compile)
            if cold
            else None
        )
        if refusal is not None:
            violations.append(refusal)
        estimate = self.estimator.estimate(
            shapes,
            role,
            cold_products=cold,
            needs_reviewer=bool(pending) and any(p.run.needs_reviewer for p in plan.runs),
        )
        spec_sha = sha256_hex(
            canonical_json(
                {
                    "kind": plan.kind,
                    "request": plan.request,
                    "runs": [
                        [p.role, m.spec_sha256]
                        for p, m in zip(plan.runs, materialised, strict=True)
                    ],
                }
            )
        )
        return Assessment(materialised, checks, code, violations, estimate, spec_sha, shapes)

    def _submit(
        self, tool: str, plan: Plan, purpose: str, token: str | None, request_sha256: str
    ) -> JobTicket | ToolError:
        role = self.limits.for_role(self.principal.role)
        if not role.may_submit:
            return self._error(
                tool, "not_entitled", f"role {self.principal.role} may not submit engine runs"
            )
        if self.enforce_run_entitlements and self.principal.legal_entities is not None:
            # Over HTTP (WP19) runs and jobs are withheld from entity-restricted callers, since
            # they carry no legal-entity coverage; a job they could never read is not started.
            return self._error(
                tool,
                "not_entitled",
                "engine runs carry no legal-entity coverage, so a caller restricted to legal "
                "entities cannot submit them",
            )
        if not purpose.strip():
            return self._error(tool, "invalid_argument", "a purpose is required")
        assessment = self._assess(plan)
        if assessment.violations or assessment.engine_code is not None:
            failed = [c for c in assessment.engine_checks if "passed" not in c]
            message = "; ".join(
                [*assessment.violations, *(failed if assessment.engine_code else [])]
            )
            return self._error(
                tool,
                _error_code(assessment.violations, assessment.engine_code),
                message or "the engine refused the run file",
                remediation="call validate_run_spec for the full report",
            )
        run_ids = [m.run_id for m in assessment.materialised]
        self.queue.record_request(
            request_sha256, tool, assessment.spec_sha256, self.principal.user_id
        )
        required = assessment.estimate.requires_approval_by
        existing = self.queue.latest_for_spec(assessment.spec_sha256)
        if existing is not None and existing.state not in ("failed", "cancelled", "timed_out"):
            existing = self._release(existing, token, tool, request_sha256)
            return self._ticket(existing, run_ids, deduplicated=True, request=request_sha256)
        everything_stored = all(self.store.exists(r) for r in run_ids)
        if not everything_stored and self.queue.active_count(self.principal.user_id) >= (
            role.max_active_jobs_per_user
        ):
            return self._error(
                tool,
                "guardrail",
                f"G-9: {self.principal.user_id} already has "
                f"{role.max_active_jobs_per_user} queued or running jobs",
                retryable=True,
            )
        state = (
            "completed"
            if everything_stored
            else ("queued" if required == "none" else "awaiting_approval")
        )
        positions = {id(p): i for i, p in enumerate(plan.runs)}
        new_runs = []
        for planned, made in zip(plan.runs, assessment.materialised, strict=True):
            parents = tuple(
                assessment.materialised[i].run_id for i in planned.parents if i < len(run_ids)
            )
            new_runs.append(
                NewRun(
                    run_id=made.run_id,
                    role=planned.role,
                    spec={
                        "config_path": str(made.path),
                        "config_sha256": made.config_sha256,
                        "spec_sha256": made.spec_sha256,
                        "run_type": planned.run.run_type,
                        "product": planned.run.product,
                        "valuation_date": planned.run.valuation_date.isoformat(),
                        "template_id": planned.run.template_id,
                        "template_lineage": self.templates.get(
                            planned.run.template_id
                        ).template_lineage,
                        "policies": planned.run.policies,
                        "months": planned.run.months,
                        "cases": [c.name for c in planned.run.cases],
                        "label": planned.label,
                        "position": positions[id(planned)],
                        "parent_run_ids": [p for p in parents if p != made.run_id],
                        "meta": planned.meta,
                        "artefacts": list(planned.run.artefacts),
                    },
                )
            )
        notes = list(plan.notes)
        if state == "awaiting_approval":
            notes.append(f"approval required by {required}")
        job, created = self.queue.create(
            kind=plan.kind,
            spec_sha256=assessment.spec_sha256,
            state=state,
            user_id=self.principal.user_id,
            role=self.principal.role,
            purpose=purpose,
            request=plan.request,
            estimate=assessment.estimate,
            runs=new_runs,
            notes=notes,
        )
        if created and state == "completed":
            for row in self.queue.runs(job.job_id):
                self.queue.update_run(
                    job.job_id, row.position, state="completed", stage="deduplicated"
                )
            self.queue.set_state(job.job_id, "completed", stage="deduplicated")
            job = self.queue.get(job.job_id) or job
        job = self._release(job, token, tool, request_sha256)
        return self._ticket(
            job, run_ids, deduplicated=not created or state == "completed", request=request_sha256
        )

    def _release(self, job: JobRow, token: str | None, tool: str, request_sha256: str) -> JobRow:
        if job.state != "awaiting_approval":
            return job
        at = datetime.now(UTC)
        required = job.estimate.requires_approval_by
        receipts, reason = self._token_receipts(job, token, tool, request_sha256, at)
        if receipts or (required == "none" and not basis_changed(job.request)):
            self.queue.release(
                job.job_id,
                uses=[self.decisions.queue_use(job.job_id, r.decision_id, at) for r in receipts],
            )
            return self.queue.get(job.job_id) or job
        if token:
            logging.getLogger(__name__).warning(
                "Compute approval refused for spec %s: %s", job.spec_sha256, reason
            )
        return job

    def _token_receipts(
        self, job: JobRow, token: str | None, tool: str, request_sha256: str, at: datetime
    ) -> tuple[tuple[DecisionReceipt, ...], str]:
        required = job.estimate.requires_approval_by
        changed = basis_changed(job.request)
        role: Literal["reviewer", "requester"] = (
            "reviewer" if changed or required == "reviewer" else "requester"
        )
        claims, reason = approvals.verified_claims(
            self.settings,
            token,
            spec_sha256=job.spec_sha256,
            user_id=self.principal.user_id,
            required=role,
            now=at,
        )
        if claims is None:
            return (), reason
        if claims.decision_id is None:
            return (), "approval token has no decision receipt"
        ok, reason = self.decisions.check(claims.decision_id, "compute", job.spec_sha256, role, at)
        if not ok:
            return (), reason
        compute = self.decisions.get(claims.decision_id)
        if (
            compute is None
            or compute.requester != claims.user_id
            or compute.role != claims.role
            or compute.expires_at != claims.expiry
            or compute.scope != self._decision_scope(job, tool, request_sha256)
        ):
            return (), "compute decision does not match the submitted request"
        if not changed:
            return (compute,), "approved"
        basis = next(
            (
                receipt
                for receipt in self.decisions.for_subject(job.spec_sha256)
                if receipt.permission == "basis"
                and receipt.decision == "approve"
                and receipt.linked == (compute.decision_id,)
                and receipt.scope == compute.scope
                and self.decisions.check(
                    receipt.decision_id, "basis", job.spec_sha256, "reviewer", at
                )[0]
            ),
            None,
        )
        if basis is None:
            return (), "a valid basis decision is required"
        return (compute, basis), "approved"

    def _decision_scope(self, job: JobRow, tool: str, request_sha256: str) -> DecisionScope:
        rows = self.queue.runs(job.job_id)
        artefacts = sorted({a for row in rows for a in row.spec.get("artefacts", ())})
        return DecisionScope(
            submit_tool=tool,
            request_sha256=request_sha256,
            spec_sha256=job.spec_sha256,
            run_ids=tuple(dict.fromkeys(row.run_id for row in rows)),
            products=tuple(sorted({row.spec["product"] for row in rows})),
            template_ids=tuple(sorted({row.spec["template_id"] for row in rows})),
            artefacts={a: self.artefacts.get(a).sha256 for a in artefacts},
        )

    def _ticket(
        self, job: JobRow, run_ids: list[str], *, deduplicated: bool, request: str
    ) -> JobTicket:
        """`spec_sha256` is the request digest a client approves (interfaces.md 5.2)."""
        ordered = list(dict.fromkeys(run_ids or [r.run_id for r in self.queue.runs(job.job_id)]))
        return JobTicket(
            job_id=job.job_id,
            run_ids=tuple(ordered),
            state=job.state,
            deduplicated=deduplicated,
            estimate=job.estimate,
            spec_sha256=request,
            kind=job.kind,
        )

    # Approvals ---------------------------------------------------------------------------------

    def issue_approval(
        self,
        spec_sha256: str,
        decision: Literal["approve", "reject"],
        note: str | None = None,
        requester: str | None = None,
        designate_official: bool = False,
    ) -> ApprovalRecord | ToolError:
        """Approve or reject a submitted request. `spec_sha256` is the request digest of
        interfaces.md 5.2 (`JobTicket.spec_sha256`) or a job spec hash. An approval returns an
        HMAC token bound to the job spec hash the request resolved to, the requester (default:
        the caller if they submitted it, else the job's submitter), the approver's role and an
        expiry; the stored record keeps no token."""
        resolved = self.queue.resolve_request(spec_sha256)
        job_spec, submitters = resolved if resolved is not None else (spec_sha256, ())
        job = self.queue.latest_for_spec(job_spec)
        if job is None or (self.enforce_run_entitlements and not self._visible(job)):
            return self._error(
                "issue_approval",
                "not_found",
                "no submitted request or job has this digest",
                remediation="submit the request without a token first; it waits for approval",
            )
        required = job.estimate.requires_approval_by
        caller = self.principal.user_id
        for_user = requester or (caller if caller in submitters else job.user_id)
        if self.principal.role == "viewer" or (
            self.principal.role == "requester" and for_user != caller
        ):
            return self._error(
                "issue_approval", "not_entitled", "a requester approves only their own jobs"
            )
        changed = basis_changed(job.request)
        if changed or designate_official:
            required = "reviewer"
        if decision == "approve" and not approvals.may_approve(self.principal.role, required):
            return self._error(
                "issue_approval",
                "not_entitled",
                f"this job needs approval by a {required}; the caller is a {self.principal.role}",
            )
        request = self.queue.request_for_spec(
            job.spec_sha256, for_user, spec_sha256 if resolved is not None else None
        )
        if request is None:
            return self._error(
                "issue_approval", "not_found", "the requester did not submit this job"
            )
        if designate_official:
            if self.principal.role not in ("reviewer", "admin"):
                return self._error("issue_approval", "not_entitled", "designation needs a reviewer")
            if decision != "approve" or not self._can_designate(job):
                return self._error(
                    "issue_approval",
                    "invalid_argument",
                    "designation needs an unmodified template valuation",
                )
        scope = self._decision_scope(job, *request)
        now = datetime.now(UTC)
        expires = approvals.expiry(self.settings, now) if decision == "approve" else None
        compute = self.decisions.issue(
            permission="compute",
            decision=decision,
            decided_by=caller,
            role=self.principal.role,
            requester=for_user,
            decided_at=now,
            expires_at=expires,
            scope=scope,
            note=note,
        )
        receipts: tuple[DecisionReceipt, ...] = (compute,)
        if decision == "approve" and (changed or designate_official):
            receipts += (
                self.decisions.issue(
                    permission="basis",
                    decision="approve",
                    decided_by=caller,
                    role=self.principal.role,
                    requester=for_user,
                    decided_at=now,
                    scope=scope,
                    linked=(compute.decision_id,),
                    note=note,
                    designated=designate_official,
                ),
            )
        for receipt in receipts:
            self.decisions.record(receipt)
            if receipt.decision == "approve":
                for artefact_id in receipt.scope.artefacts:
                    self.artefacts.record_decision(artefact_id, receipt)
        token = (
            approvals.sign(
                self.settings,
                spec_sha256=job.spec_sha256,
                user_id=for_user,
                role=self.principal.role,
                expires_at=expires,
                decision_id=compute.decision_id,
            )
            if expires is not None
            else None
        )
        record = ApprovalRecord(
            interrupt="approve_override" if changed else "approve_compute",
            decision=decision,
            decided_by=caller,
            role=self.principal.role,
            decided_at=now,
            spec_sha256=spec_sha256,
            approval_token=token,
            note=compute.note,
            decision_id=compute.decision_id,
            requester=for_user,
            expires_at=expires,
            receipts=receipts,
        )
        self.queue.record_approval(
            StoredApproval(
                approval_id="apr_" + uuid.uuid4().hex[:16],
                spec_sha256=job.spec_sha256,
                request_sha256=spec_sha256 if resolved is not None else None,
                requester=for_user,
                expires_at=expires.timestamp() if expires is not None else None,
                record=record,
            )
        )
        if decision == "reject" and job.state == "awaiting_approval":
            self.queue.reject(job.job_id, f"rejected by {caller}")
        return record

    def _can_designate(self, job: JobRow) -> bool:
        if job.kind != "run":
            return False
        spec = RunSpec.model_validate(job.request)
        return (
            spec
            == RunSpec(template_id=spec.template_id, product=spec.product, run_type="Valuation")
            and self.templates.get(spec.template_id).counterfactual_of is None
        )

    def get_decision(self, decision_id: str) -> DecisionView | ToolError:
        """Return a verified engine decision visible under the job's entitlements, with its
        revocations."""
        view = self.decisions.view(decision_id)
        if view is not None and view.receipt.permission != "release":
            job = self.queue.latest_for_spec(view.receipt.subject_sha256)
            if job is not None and self._visible(job):
                return view
        return self._error("get_decision", "not_found", "unknown decision")

    def revoke_decision(
        self, decision_id: str, note: str | None = None
    ) -> DecisionReceipt | ToolError:
        """A reviewer may append a revocation of a visible engine decision."""
        if isinstance(self.get_decision(decision_id), ToolError):
            return self._error("revoke_decision", "not_found", "unknown decision")
        if self.principal.role not in ("reviewer", "admin"):
            return self._error("revoke_decision", "not_entitled", "revocation needs a reviewer")
        revoked = self.decisions.revoke(
            decision_id, self.principal.user_id, note, role=self.principal.role
        )
        if revoked is None:
            return self._error("revoke_decision", "invalid_argument", "decision cannot be revoked")
        return revoked

    # Jobs --------------------------------------------------------------------------------------

    def _status(self, job: JobRow) -> JobStatus:
        runs = self.queue.runs(job.job_id)
        completed: list[RunRef] = []
        seen: set[str] = set()
        for row in runs:
            if (
                row.state == "completed"
                and row.run_id not in seen
                and self.store.exists(row.run_id)
            ):
                ref = self.store.ref(row.run_id)
                if isinstance(ref, RunRef):
                    completed.append(ref)
                    seen.add(row.run_id)
        stage = job.stage
        if job.state == "awaiting_approval":
            stage = "awaiting approval"
        return JobStatus(
            job_id=job.job_id,
            state=job.state,
            stage=stage,
            completed_runs=tuple(completed),
            elapsed_seconds=round(job.elapsed(), 3),
            error=pseudonymise(job.error, self.settings) if job.error else None,
        )

    def _visible(self, job: JobRow) -> bool:
        """Reviewers and admins see every job; anyone else sees the jobs they own and the jobs
        their own submissions joined, a deduplicated spec included (plan section 5)."""
        if self.enforce_run_entitlements:
            if self.principal.legal_entities is not None:
                return False  # The queue has no verified entity coverage for historical jobs.
            if self.principal.products is not None:
                runs = self.queue.runs(job.job_id)
                if not runs or not all(
                    self.principal.may_see(row.spec.get("product", "")) for row in runs
                ):
                    return False
        return (
            self.principal.role in ("reviewer", "admin")
            or job.user_id == self.principal.user_id
            or self.queue.submitted(job.spec_sha256, self.principal.user_id)
        )

    def get_job(self, job_id: str) -> JobStatus | ToolError:
        """A job's state, current engine stage and completed runs."""
        job = self.queue.get(job_id)
        if job is None or not self._visible(job):
            return self._error("get_job", "not_found", f"unknown job {job_id}")
        return self._status(job)

    async def wait_job(self, job_id: str, timeout_s: int = 20) -> JobStatus | ToolError:
        """Wait up to `timeout_s` (at most 25) seconds for a job to finish or to need approval."""
        deadline = time.monotonic() + max(0, min(timeout_s, MAX_WAIT_SECONDS))
        while True:
            job = self.queue.get(job_id)
            if job is None or not self._visible(job):
                return self._error("wait_job", "not_found", f"unknown job {job_id}")
            if job.state in TERMINAL or job.state == "awaiting_approval":
                return self._status(job)
            if time.monotonic() >= deadline:
                return self._status(job)
            await asyncio.sleep(0.25)

    def cancel_job(self, job_id: str) -> JobStatus | ToolError:
        """Cancel a job. A running job's worker process is stopped and its partial output is
        quarantined, never ingested."""
        job = self.queue.get(job_id)
        if job is None or not self._visible(job):
            return self._error("cancel_job", "not_found", f"unknown job {job_id}")
        if job.state in TERMINAL:
            return self._status(job)
        updated = self.queue.request_cancel(job_id)
        assert updated is not None
        return self._status(updated)

    def list_jobs(self, limit: int = 50) -> list[JobStatus]:
        """Recent jobs: every job for reviewers, else the caller's own and those they joined."""
        mine = None if self.principal.role in ("reviewer", "admin") else self.principal.user_id
        return [
            self._status(job)
            for job in self.queue.list_jobs(limit=min(limit, 500), user_id=mine)
            if not self.enforce_run_entitlements or self._visible(job)
        ]

    def get_run(self, run_id: str) -> RunRef | ToolError:
        """A stored engine run's reference."""
        try:
            ref = self.store.ref(run_id)
            self.catalog.ensure(run_id)  # WP22: a run stored by another replica
        except RunStoreError:
            return self._error("get_run", "not_found", f"unknown run {run_id}")
        except (CatalogError, OSError) as error:
            return self._error(
                "get_run", "unavailable", f"run {run_id} could not be read: {type(error).__name__}"
            )
        if isinstance(ref, SavedRunRef):
            return self._error(
                "get_run", "not_found", f"{run_id} is a saved reference; use actuarial-data"
            )
        if not all(self.principal.may_see(p) for p in ref.products):
            return self._error("get_run", "not_entitled", f"not entitled to {run_id}")
        if self.enforce_run_entitlements and self.principal.legal_entities is not None:
            return self._error("get_run", "not_entitled", f"not entitled to {run_id}")
        return ref

    def get_run_standing(self, run_ids: list[str]) -> dict[str, RunStanding]:
        """Return the standing of the stored runs within the caller's entitlements, with the
        decisions about each run that were withdrawn."""
        result: dict[str, RunStanding] = {}
        if self.enforce_run_entitlements and self.principal.legal_entities is not None:
            return result
        for run_id in dict.fromkeys(run_ids):
            if not is_run_id(run_id):
                continue
            try:
                ref = self.store.ref(run_id)
            except RunStoreError:
                continue
            if all(self.principal.may_see(p) for p in ref.products):
                result[run_id] = RunStanding(
                    standing=run_standing(self.store, self.decisions, run_id),
                    withdrawn=self.decisions.withdrawn(run_id),
                )
        return result

    def get_cashflow_vectors(
        self,
        run_id: str,
        columns: list[str],
        steps: tuple[int, int] | None = None,
        scenario: str | None = None,
        case: str = "Base",
    ) -> list[EvidenceItem] | ToolError:
        """Aggregate projection vectors by column, as evidence (one item per column)."""
        ref = self.get_run(run_id)
        if isinstance(ref, ToolError):
            return ref
        if not columns or len(columns) > 50:
            return self._error(
                "get_cashflow_vectors", "invalid_argument", "ask for 1 to 50 columns"
            )
        product = ref.products[0]
        items = []
        try:
            for column in columns:
                items.append(
                    column_evidence(
                        self.catalog,
                        run_id,
                        aggregate_table(product, case),
                        column,
                        steps=steps,
                        scenario=scenario,
                        label=f"{column_label(column)} ({product}, {case}), by projection step",
                        filters={"product": product, "case": case},
                        tool="get_cashflow_vectors",
                    )
                )
        except (EvidenceError, RunStoreError) as error:
            return self._error("get_cashflow_vectors", "not_found", str(error))
        self.evidence.put(items)
        return items

    # Composite results ------------------------------------------------------------------------

    def _composite_job(self, job_id: str, kind: str, tool: str) -> JobRow | ToolError:
        job = self.queue.get(job_id)
        if job is None or not self._visible(job):
            return self._error(tool, "not_found", f"unknown job {job_id}")
        if job.kind != kind:
            return self._error(tool, "invalid_argument", f"{job_id} is a {job.kind} job")
        if job.state != "completed":
            return self._error(
                tool,
                "unavailable",
                f"{job_id} is {job.state}",
                retryable=job.state not in TERMINAL,
                remediation="wait_job until the job completes",
            )
        return job

    def _value(
        self, run_id: str, product: str, case: str, column: str, step: int, tool: str
    ) -> EvidenceItem:
        return column_evidence(
            self.catalog,
            run_id,
            aggregate_table(product, case),
            column,
            step=step,
            label=f"{column_label(column)} ({product}, {case}), step {step}",
            filters={"product": product, "case": case},
            tool=tool,
        )

    def _reproduction(
        self,
        role: Literal["opening", "closing", "base"],
        product: str,
        candidate: tuple[str, str],
        official: str,
    ) -> ReproductionCheck:
        run_id, case = candidate
        compared: list[str] = []
        verdicts: list[str] = []
        errors: list[str] = []
        for name in (aggregate_table, seriatim_table):
            golden_name = name(product, "Base")
            try:
                golden = self.store.table(official, golden_name)
                mine = self.store.table(run_id, name(product, case))
            except RunStoreError:
                continue
            outcome = reproduces(
                self.store.run_dir(run_id) / "original" / mine.source,
                self.store.run_dir(official) / "original" / golden.source,
                classes=golden.classes,
            )
            compared.append(golden_name)
            verdicts.append(outcome.verdict)
            errors.extend(outcome.errors[:3])
        if not compared:
            verdict = "different"
            errors.append("no comparable output tables")
        elif "different" in verdicts:
            verdict = "different"
        elif "within_tolerance" in verdicts:
            verdict = "within_tolerance"
        else:
            verdict = "bitwise"
        return ReproductionCheck(
            role=role,
            candidate_run_id=run_id,
            candidate_case=case,
            official_run_id=official,
            tables=tuple(compared),
            verdict=verdict,
            errors=tuple(errors),
        )

    def get_aoc_result(self, job_id: str) -> AocResult | ToolError:
        """Runs per step, step movements (attribution.sequential), the telescoping check and
        the A6 reproduction verdicts of a completed analysis of change."""
        job = self._composite_job(job_id, "aoc", "get_aoc_result")
        if isinstance(job, ToolError):
            return job
        request = AocRequest.model_validate(
            {k: v for k, v in job.request.items() if k not in ("mechanism", "step_names")}
        )
        runs = self.queue.runs(job_id)
        by_role = {r.role: r for r in runs}
        product = runs[0].spec["product"]
        mechanism = job.request["mechanism"]
        steps: list[StepRun] = []
        if mechanism == "native_cases":
            chain = by_role["chain"]
            for meta in chain.spec["meta"]["steps"]:
                steps.append(
                    StepRun(
                        index=meta["index"],
                        name=meta["name"],
                        run_id=chain.run_id,
                        case=meta["case"],
                        switched=tuple(meta["switched"]),
                    )
                )
        else:
            for row in runs:
                if row.role == "step":
                    meta = row.spec["meta"]["step"]
                    steps.append(
                        StepRun(
                            index=meta["index"],
                            name=meta["name"],
                            run_id=row.run_id,
                            switched=tuple(meta["switched"]),
                        )
                    )
        steps.sort(key=lambda s: s.index)
        opening_id = by_role["official_opening"].run_id
        closing_id = by_role["official_closing"].run_id
        config = aoc_config().products[product]
        measures = []
        evidence: list[EvidenceItem] = []
        opening_date = date.fromisoformat(by_role["official_opening"].spec["valuation_date"])
        closing_date = date.fromisoformat(by_role["official_closing"].spec["valuation_date"])
        elapsed = (closing_date.year - opening_date.year) * 12 + (
            closing_date.month - opening_date.month
        )
        try:
            for column in config.headline:
                values = [
                    self._value(s.run_id, product, s.case, column, config.step, "get_aoc_result")
                    for s in steps
                ]
                named = [(f"S{s.index} {s.name}", v) for s, v in zip(steps, values, strict=True)]
                movements = []
                for k in range(1, len(values)):
                    item, _ = derive(
                        "attribution.sequential",
                        {"values_by_step": named},
                        label=f"{column_label(column)}: movement of step {steps[k].name}",
                        unit=values[k].unit,
                        sign_convention="signed_movement",
                        select=_movement(k),
                        measure=column,
                        step=config.step,
                        filters={"product": product, "aoc_step": steps[k].name},
                    )
                    movements.append(item)
                residual_item, chain_result = derive(
                    "attribution.sequential",
                    {"values_by_step": named},
                    label=f"{column_label(column)}: telescoping residual of the chain",
                    unit=values[0].unit,
                    sign_convention="signed_movement",
                    select="residual",
                    measure=column,
                    step=config.step,
                    filters={"product": product, "aoc": "residual"},
                )
                ranking = (
                    rank_drivers(
                        [(steps[k].name, m.value or 0.0) for k, m in enumerate(movements, 1)]
                    )
                    if movements
                    else None
                )
                expected = None
                if request.include_expected_rollforward:
                    try:
                        expected = self._value(
                            opening_id,
                            product,
                            "Base",
                            column,
                            config.step + elapsed,
                            "get_aoc_result",
                        )
                    except EvidenceError:
                        expected = None
                measures.append(
                    AocMeasureResult(
                        column=column,
                        step=config.step,
                        values=tuple(values),
                        movements=tuple(movements),
                        telescoping=TelescopingCheck(
                            opening=chain_result.opening,
                            closing=chain_result.closing,
                            total=chain_result.total,
                            residual=chain_result.residual,
                            allowed=chain_result.allowed,
                            telescopes=chain_result.telescopes,
                            evidence_id=residual_item.evidence_id,
                        ),
                        primary_driver=ranking.primary if ranking else None,
                        tied=ranking.tied if ranking else (),
                        expected_rollforward=expected,
                        elapsed_months=elapsed if request.include_expected_rollforward else None,
                    )
                )
                evidence += [*values, *movements, residual_item, *([expected] if expected else [])]
        except (EvidenceError, RunStoreError) as error:
            return self._error("get_aoc_result", "internal", str(error))
        reproduction = []
        if request.reproduce_official:
            reproduction = [
                self._reproduction(
                    "opening", product, (steps[0].run_id, steps[0].case), opening_id
                ),
                self._reproduction(
                    "closing", product, (steps[-1].run_id, steps[-1].case), closing_id
                ),
            ]
        self.evidence.put(evidence)
        notes = list(job.notes)
        if steps and steps[0].run_id == opening_id:
            notes.append("S0 is the official opening run (the same computation, so one run)")
        if steps and steps[-1].run_id == closing_id:
            notes.append("Sn is the official closing run (the same computation, so one run)")
        return AocResult(
            job_id=job_id,
            product=product,
            mechanism=mechanism,
            opening_template_id=request.opening_template_id,
            closing_template_id=request.closing_template_id,
            official_opening_run_id=opening_id,
            official_closing_run_id=closing_id,
            steps=tuple(steps),
            measures=tuple(measures),
            reproduction=tuple(reproduction),
            reproduced=bool(reproduction)
            and all(r.verdict in ("bitwise", "within_tolerance") for r in reproduction),
            notes=tuple(notes),
        )

    def get_ladder_result(self, job_id: str) -> LadderResult | ToolError:
        """Every point of a completed shock ladder: run, case or derived curve, and values."""
        job = self._composite_job(job_id, "shock_ladder", "get_ladder_result")
        if isinstance(job, ToolError):
            return job
        runs = self.queue.runs(job_id)
        product = runs[0].spec["product"]
        config = aoc_config().ladder.get(product)
        if config is None:
            return self._error(
                "get_ladder_result", "capability", f"no ladder columns for {product}"
            )
        points_meta: list[tuple[str, dict[str, Any]]] = []
        for row in runs:
            meta = row.spec["meta"]
            if "points" in meta:
                points_meta += [(row.run_id, p) for p in meta["points"]]
            elif "point" in meta:
                points_meta.append((row.run_id, meta["point"]))
        include_base = job.request.get("include_base", True)
        points = []
        evidence: list[EvidenceItem] = []
        try:
            for run_id, meta in sorted(
                points_meta, key=lambda p: (p[1]["magnitude"] != 0.0, p[1]["magnitude"])
            ):
                if meta["magnitude"] == 0.0 and meta["case"] == "Base" and not include_base:
                    continue
                values = tuple(
                    self._value(run_id, product, meta["case"], c, config.step, "get_ladder_result")
                    for c in config.columns
                )
                evidence += values
                points.append(
                    LadderPoint(
                        magnitude=float(meta["magnitude"]),
                        run_id=run_id,
                        case=meta["case"],
                        artefact_id=meta.get("artefact_id"),
                        values=values,
                    )
                )
        except (EvidenceError, RunStoreError) as error:
            return self._error("get_ladder_result", "internal", str(error))
        self.evidence.put(evidence)
        return LadderResult(
            job_id=job_id,
            product=product,
            risk=job.request["risk"],
            mode=job.request["mode"],
            mechanism=job.request["mechanism"],
            step=config.step,
            columns=config.columns,
            points=tuple(points),
            notes=job.notes,
        )

    # Sandbox -----------------------------------------------------------------------------------

    def run_sandboxed_script(
        self, script: str, evidence_ids: list[str], purpose: str
    ) -> AnalyticResult | ToolError:
        """Run a short Python script in the restricted sandbox (no network, no files outside a
        temporary folder, resource limits). Inputs are the evidence items' values by id; its
        named scalar and vector outputs become derived evidence (`sandbox:<sha256>`)."""
        if not purpose.strip():
            return self._error("run_sandboxed_script", "invalid_argument", "a purpose is required")
        items = []
        for evidence_id in dict.fromkeys(evidence_ids):
            item = self.evidence.get(evidence_id)
            if item is None:
                return self._error(
                    "run_sandboxed_script",
                    "not_found",
                    f"evidence {evidence_id} was not produced by this server",
                )
            if self.enforce_run_entitlements and (
                not item.provenance.run_ids
                or any(
                    isinstance(self.get_run(run_id), ToolError)
                    for run_id in item.provenance.run_ids
                )
            ):
                return self._error(
                    "run_sandboxed_script",
                    "not_entitled",
                    "Evidence sources are outside your access",
                )
            items.append(item)
        inputs: dict[str, Any] = {}
        for item in items:
            if item.shape == "scalar":
                inputs[item.evidence_id] = item.value
            elif item.shape == "vector":
                inputs[item.evidence_id] = list(item.vector or ())
            else:
                return self._error(
                    "run_sandboxed_script", "invalid_argument", "table evidence is not supported"
                )
        response = run_sandbox_process({"script": script, "inputs": inputs})
        if not response.get("ok"):
            return self._error(
                "run_sandboxed_script",
                "invalid_argument",
                str(response.get("error", "the script failed")),
            )
        digest = sha256_hex(script.encode("utf-8"))
        function = f"sandbox:{digest}"
        run_ids = sorted({r for item in items for r in item.provenance.run_ids})
        files = {(f.path, f.sha256): f for item in items for f in item.provenance.source_files}
        units = {item.unit for item in items}
        unit = units.pop() if len(units) == 1 else "ratio"
        arguments = {"script_sha256": digest, "evidence_ids": [i.evidence_id for i in items]}
        now = datetime.now(UTC)
        derived = []
        for name, value in sorted(response["outputs"].items()):
            scalar = None if isinstance(value, list) else float(value)
            vector = tuple(float(v) for v in value) if isinstance(value, list) else None
            derived.append(
                seal(
                    EvidenceItem(
                        evidence_id=unsealed_id(),
                        label=f"{name} (sandbox: {purpose.strip()[:80]})",
                        measure=name,
                        unit=unit,
                        sign_convention="signed_movement",
                        shape="scalar" if vector is None else "vector",
                        value=scalar,
                        vector=vector,
                        provenance=Provenance(
                            run_ids=tuple(run_ids),
                            source_files=tuple(files[k] for k in sorted(files, key=str)),
                            function=function,
                            function_version="sandbox@1",
                            arguments_sha256=sha256_hex(canonical_json(arguments)),
                            parents=tuple(i.evidence_id for i in items),
                            arguments=arguments,
                            tool=tool_name("run_sandboxed_script"),
                            computed_at=now,
                            result_sha256=result_sha256(value=scalar, vector=vector),
                        ),
                    )
                )
            )
        self.evidence.put(derived)
        return AnalyticResult(
            function=function, evidence=tuple(derived), parents=tuple(i.evidence_id for i in items)
        )

    # Estimator refit ---------------------------------------------------------------------------

    def refit_estimator(self) -> None:
        """Refit the cost coefficients from this workspace's completed runs."""
        observations = [
            Observation(
                product=spec["product"],
                policies=int(spec["policies"]),
                months=int(spec["months"]),
                paths=1,
                cases=len(spec.get("cases", [])),
                seconds=seconds,
            )
            for _, spec, seconds in self.queue.completed_observations()
        ]
        self.estimator.refit(observations)


def _movement(k: int) -> Callable[[Any], float | None]:
    """Select the movement of step k (1-based) from a SequentialAttribution."""

    def select(result: Any) -> float | None:
        value: float = result.movements[k - 1].value
        return value

    return select


def run_sandbox_process(request: dict[str, Any], timeout: float = 60.0) -> dict[str, Any]:
    """Run the sandbox runner (`mcp_servers.sandbox.runner`) as its own process.

    The engine server and the sandbox are independent packages; they meet only through this
    process boundary and JSON."""
    try:
        done = subprocess.run(
            [sys.executable, "-I", "-m", "avk_agents.mcp_servers.sandbox.runner"],
            input=json.dumps(request).encode("utf-8"),
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "the sandbox did not answer in time"}
    try:
        answer: dict[str, Any] = json.loads(done.stdout.decode("utf-8") or "{}")
    except ValueError:
        return {"ok": False, "error": "the sandbox gave no readable answer"}
    return answer
