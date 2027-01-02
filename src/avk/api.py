"""Public library entry points; may use orchestration and runtime, never the UI."""

from collections import abc
from collections.abc import Callable, Sequence
from datetime import date, datetime
from importlib.metadata import version as distribution_version
from pathlib import Path
from typing import Any

import polars as pl

from avk.analysis.contributions import Contributions as Contributions
from avk.analysis.contributions import largest_contributions as largest_contributions
from avk.analysis.contributions import policy_contributions as policy_contributions
from avk.analysis.convergence import Convergence as Convergence
from avk.analysis.convergence import convergence as convergence
from avk.analysis.experience import ExperienceStudy as ExperienceStudy
from avk.analysis.experience import Proposal as Proposal
from avk.analysis.experience import experience_study as experience_study
from avk.analysis.experience import propose_table as propose_table
from avk.analysis.experience import shadow_run as shadow_run
from avk.analysis.movement import MovementExplanation as MovementExplanation
from avk.analysis.movement import MovementStep as MovementStep
from avk.analysis.movement import explain_movement as explain_movement
from avk.analysis.shock_scope import ShockScope as ShockScope
from avk.analysis.shock_scope import shock_scope as shock_scope
from avk.demo.generate import PRODUCTS as DEMO_PRODUCTS
from avk.demo.generate import generate as _generate_demo
from avk.inputs.rules import RULES
from avk.onboarding.basis import BasisItem as BasisItem
from avk.onboarding.basis import basis_checklist as basis_checklist
from avk.onboarding.contracts import PolicyContract as PolicyContract
from avk.onboarding.contracts import PolicyField as PolicyField
from avk.onboarding.contracts import UnitChoice as UnitChoice
from avk.onboarding.contracts import policy_contract as _policy_contract
from avk.onboarding.converting import Exclusion as Exclusion
from avk.onboarding.converting import Rejection as Rejection
from avk.onboarding.excel_assist import map_workbook as map_workbook
from avk.onboarding.importing import ImportExample as ImportExample
from avk.onboarding.importing import ImportPreview as ImportPreview
from avk.onboarding.importing import ImportResult as ImportResult
from avk.onboarding.importing import ImportRows as ImportRows
from avk.onboarding.importing import ImportVerification as ImportVerification
from avk.onboarding.importing import preview_import as preview_import
from avk.onboarding.importing import use_import as use_import
from avk.onboarding.importing import verify_import as verify_import
from avk.onboarding.importing import write_import as write_import
from avk.onboarding.mapping import FieldMapping as FieldMapping
from avk.onboarding.mapping import Mapping as Mapping
from avk.onboarding.mapping import answer as _answer_mapping
from avk.onboarding.mapping import confirm as _confirm_mapping
from avk.onboarding.mapping import load_mapping as load_mapping
from avk.onboarding.mapping import save_mapping as save_mapping
from avk.onboarding.proposal import Option as Option
from avk.onboarding.proposal import Question as Question
from avk.onboarding.proposal import open_questions as _mapping_questions
from avk.onboarding.proposal import propose as _propose_mapping
from avk.onboarding.reading import read_source as _read_policy_source
from avk.onboarding.source import SourceOptions as SourceOptions
from avk.onboarding.source import SourceTable as SourceTable
from avk.onboarding.totals import Control as Control
from avk.onboarding.totals import ControlResult as ControlResult
from avk.onboarding.totals import Total as Total
from avk.onboarding.totals import TotalGroup as TotalGroup
from avk.products.participating.scenario_report import par_supportability as par_supportability
from avk.replication import Replica as Replica
from avk.replication import VerifyReport as VerifyReport
from avk.replication import replicate as replicate
from avk.replication import verify_excel as verify_excel
from avk.review import Correction as Correction
from avk.review import PackChanges as PackChanges
from avk.review import PackReplay as PackReplay
from avk.review import PackVerification as PackVerification
from avk.review import ReviewPack as ReviewPack
from avk.review import TableReplay as TableReplay
from avk.review import answer_correction as answer_correction
from avk.review import compare_review_packs as compare_review_packs
from avk.review import read_corrections as read_corrections
from avk.review import replay_review_pack as replay_review_pack
from avk.review import request_correction as request_correction
from avk.review import verify_review_pack as verify_review_pack
from avk.review import write_review_pack as write_review_pack
from avk.review.trace import RunTrace as RunTrace
from avk.runs import jobs as _jobs
from avk.runs import scenario_statistics as _scenario_statistics
from avk.runs.check import Check as Check
from avk.runs.check import CheckReport as CheckReport
from avk.runs.check import Diagnosis as Diagnosis
from avk.runs.check import check as check
from avk.runs.check import diagnose as diagnose
from avk.runs.check import preflight as preflight
from avk.runs.compile import KernelInfo as KernelInfo
from avk.runs.compile import compile_products
from avk.runs.config import RunConfig as RunConfig
from avk.runs.config import load_run_config as load_run_config
from avk.runs.context import RunResult as RunResult
from avk.runs.estimates import RunEstimate as RunEstimate
from avk.runs.estimates import estimate_run as estimate_run
from avk.runs.guarantee_cost import GuaranteeCost as GuaranteeCost
from avk.runs.guarantee_cost import guarantee_cost as guarantee_cost
from avk.runs.jobs import AttemptStatus as AttemptStatus
from avk.runs.jobs import JobError as JobError
from avk.runs.jobs import JobReplay as JobReplay
from avk.runs.jobs import JobResult as JobResult
from avk.runs.jobs import JobShards as JobShards
from avk.runs.jobs import JobStatus as JobStatus
from avk.runs.jobs import JobTable as JobTable
from avk.runs.jobs import JobVerification as JobVerification
from avk.runs.jobs import ShardStatus as ShardStatus
from avk.runs.jobs import copy_table as copy_table
from avk.runs.jobs import result_index as result_index
from avk.runs.jobs import verify_table as verify_table
from avk.runs.migrate import RunFileMigration as RunFileMigration
from avk.runs.migrate import migrate_run_file as migrate_run_file
from avk.runs.migrate import run_file_settings as run_file_settings
from avk.runs.operator import assumptions as _assumptions
from avk.runs.operator import compare as _compare
from avk.runs.operator import governance as _governance
from avk.runs.operator import report as _report
from avk.runs.operator.assumptions import AssumptionSet as AssumptionSet
from avk.runs.operator.changes import CHANGE_METRICS as CHANGE_METRICS
from avk.runs.operator.changes import CHANGE_OVER_ABSOLUTE_BASE as CHANGE_OVER_ABSOLUTE_BASE
from avk.runs.operator.changes import CHANGE_OVER_SIGNED_BASE as CHANGE_OVER_SIGNED_BASE
from avk.runs.operator.changes import ChangeMetric as ChangeMetric
from avk.runs.operator.compare import Comparison as Comparison
from avk.runs.operator.compare import ComparisonError as ComparisonError
from avk.runs.operator.compare import Side as Side
from avk.runs.operator.compare import Trace as Trace
from avk.runs.operator.governance import ApprovalStatus as ApprovalStatus
from avk.runs.operator.governance import Decision as Decision
from avk.runs.operator.governance import GovernanceError as GovernanceError
from avk.runs.operator.governance import GovernedJob as GovernedJob
from avk.runs.operator.governance import GovernedReplay as GovernedReplay
from avk.runs.operator.governance import JobGovernance as JobGovernance
from avk.runs.operator.report import JobProgress as JobProgress
from avk.runs.pairing import PairCheck as PairCheck
from avk.runs.pairing import currency_of as currency_of
from avk.runs.pairing import pair_checks as pair_checks
from avk.runs.pairing import pair_currency as pair_currency
from avk.runs.pairing import pair_digest as pair_digest
from avk.runs.par_calibration import par_calibrate as par_calibrate
from avk.runs.par_sensitivities import par_sensitivities as par_sensitivities
from avk.runs.readiness import run_kernels as run_kernels
from avk.runs.registry import run as run_config
from avk.runs.result_names import column_label as column_label
from avk.runs.result_names import column_name as column_name
from avk.runs.result_names import in_currency as in_currency
from avk.runs.result_names import product_label as product_label
from avk.runs.result_names import run_type_label as run_type_label
from avk.runs.result_names import with_column_names as with_column_names
from avk.runs.scenario_statistics import tvog as tvog
from avk.runs.scenario_statistics import ul_tvog as ul_tvog
from avk.runs.scope import RunScope as RunScope
from avk.runs.scope import resolve_scope as resolve_scope
from avk.runs.scope import scope_differences as scope_differences
from avk.runs.ul_compliance import AdditionsReport as AdditionsReport
from avk.runs.ul_compliance import ComplianceReport as ComplianceReport
from avk.runs.ul_compliance import Illustration as Illustration
from avk.runs.ul_compliance import ul_compliance as ul_compliance
from avk.runs.ul_compliance import ul_illustration as ul_illustration
from avk.runs.ul_compliance import ul_residual_additions as ul_residual_additions
from avk.runs.workbench import FieldInfo as FieldInfo
from avk.runs.workbench import InputInfo as InputInfo
from avk.runs.workbench import OutputColumn as OutputColumn
from avk.runs.workbench import ProductInfo as ProductInfo
from avk.runs.workbench import RunDescription as RunDescription
from avk.runs.workbench import RunFileContent as RunFileContent
from avk.runs.workbench import TableInfo as TableInfo
from avk.runs.workbench import catalog as catalog
from avk.runs.workbench import describe_run as describe_run
from avk.runs.workbench import identifier_column as identifier_column
from avk.runs.workbench import read_input as read_input
from avk.runs.workbench import read_run_file_content as read_run_file_content
from avk.runs.workbench import spell_run_file as spell_run_file
from avk.runtime.errors import AvkError as AvkError
from avk.runtime.errors import ConfigError as ConfigError
from avk.runtime.errors import Finding as Finding
from avk.runtime.errors import FormulaError as FormulaError
from avk.runtime.errors import InputError as InputError
from avk.runtime.errors import KernelError as KernelError
from avk.runtime.errors import Occurrence as Occurrence
from avk.runtime.errors import OutputError as OutputError

summarize_scenarios = _scenario_statistics.summarize


def capability_manifest(products: Sequence[str] = ()) -> dict[str, Any]:
    """Report run support, conditions and restrictions for this build."""
    from avk.runs.capabilities import capability_manifest as manifest

    return manifest(products)


def capabilities() -> pl.DataFrame:
    """The capability matrix: one row per registered product, run mode and basis.
    `Supported` is null for a product that keeps its own run-type checks."""
    from avk.products.registry import ProductRegistry

    return ProductRegistry.default().capability_matrix()


def version() -> str:
    """Return the installed version, single-sourced in pyproject.toml."""
    return distribution_version("actuary-valuation-kit")


def compile(
    codes: Sequence[str] = (),
    *,
    device: str = "cpu",
    explain: bool = False,
    listing: bool = False,
) -> list[KernelInfo]:
    """Each product (every registered code when `codes` is empty; a code may also be a path to
    a product source file): with `explain`, checked, scheduled and described; with `listing`,
    also emitted and identified without compiling; otherwise built through the disk cache in
    `AVK_CACHE_DIR`, reporting each identity and `cache_hit`."""
    return compile_products(codes, device=device, explain=explain, listing=listing)


def run(
    config: str | Path | RunConfig,
    *,
    root: str | Path | None = None,
    progress: Any = None,
    diagnostics: str | Path | None = None,
    output: str | Path | None = None,
    write_policy_capital: bool = False,
    expected_scope: str | None = None,
) -> RunResult:
    """Validate, project and write one run. `diagnostics` names a folder for every column of
    every policy-month and the input dumps (a development aid for small books).
    output replaces the configured output folder, including for failed settings validation.
    write_policy_capital exports the supported product's scoped StressCapital feed.
    expected_scope requires the checked scope to match this digest before projection."""
    return run_config(
        config,
        root=root,
        progress=progress,
        diagnostics=diagnostics,
        output=output,
        write_policy_capital=write_policy_capital,
        expected_scope=expected_scope,
    )


def demo_products() -> tuple[str, ...]:
    """Product codes the invented demonstration books cover."""
    return (*DEMO_PRODUCTS, "UNIT_LINKED", "PARTICIPATING")


def generate_demo(
    folder: str | Path, product: str, count: int, seed: int = 209, *, features: bool = False
) -> Path:
    """Write an invented demonstration book (inputs and run files) into `folder` and
    return its valuation run file."""
    return _generate_demo(Path(folder), product, count, seed, features=features)


def submit_job(
    config: str | Path,
    *,
    store: str | Path | None = None,
    root: str | Path | None = None,
    snapshot: str | Path | None = None,
    detach: bool = False,
    progress: Callable[[dict[str, Any]], None] | None = None,
    stale_after: float | None = None,
) -> JobStatus:
    """Submit a run file as a job in `store` (default `AVK_JOB_STORE`, else `./avk-jobs`) and
    run it here to a terminal state, or in a background process with `detach`. A failed or
    cancelled job is a returned state, not an exception. `snapshot` names a custodian folder
    that receives a private, relocatable copy of every input for `replay_job`. `progress`
    receives job events (claimed, stage, table)."""
    return _jobs.submit(
        config,
        store=store,
        root=root,
        snapshot=snapshot,
        detach=detach,
        progress=progress,
        stale_after=stale_after,
    )


def resume_job(
    job_id: str,
    *,
    store: str | Path | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
    detach: bool = False,
) -> JobStatus:
    """Run the next attempt of a job whose worker stopped (after a restart); with `detach`,
    in a background process."""
    return _jobs.resume(job_id, store=store, progress=progress, detach=detach)


def job_status(job_id: str, *, store: str | Path | None = None) -> JobStatus:
    """The job's state and every attempt's state."""
    return _jobs.status(job_id, store=store)


def list_jobs(*, store: str | Path | None = None) -> list[JobStatus]:
    """Every job in the store, oldest first."""
    return _jobs.list_jobs(store=store)


def wait_job(
    job_id: str, *, store: str | Path | None = None, timeout: float | None = None
) -> JobStatus:
    """Follow a job until it is terminal or interrupted (or `timeout` seconds pass)."""
    return _jobs.wait(job_id, store=store, timeout=timeout)


def cancel_job(job_id: str, *, store: str | Path | None = None, wait: float = 0.0) -> JobStatus:
    """Request cancellation; wait up to `wait` seconds for the job's terminal state."""
    return _jobs.cancel(job_id, store=store, wait=wait)


def job_result(job_id: str, *, store: str | Path | None = None) -> JobResult:
    """A succeeded job's published, typed results; raises JobError otherwise."""
    return _jobs.result(job_id, store=store)


def job_manifest(job_id: str, *, store: str | Path | None = None) -> dict[str, Any]:
    """A finished job's shareable manifest: no paths, credentials or policy rows."""
    return _jobs.manifest(job_id, store=store).model_dump(mode="json", by_alias=True)


def verify_job(job_id: str, *, store: str | Path | None = None) -> JobVerification:
    """Check a job's published results and the inputs it read, by logical name."""
    return _jobs.verify(job_id, store=store)


def replay_job(
    snapshot: str | Path,
    *,
    store: str | Path | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> JobReplay:
    """Run a custodian snapshot again as a new job and compare it with the original."""
    return _jobs.replay(snapshot, store=store, progress=progress)


# Operator: output dictionary, comparison and trace, approvals, run record ------------------


def output_dictionary(codes: Sequence[str] = (), *, run_type: str = "Valuation") -> pl.DataFrame:
    """One row per output column of each product (every registered product when `codes` is
    empty): table, kind, units, sign, basis, step, how to aggregate it, a ratio's numerator
    and denominator, the owning formula, its expression and the evidence for its kind."""
    from avk.runs.operator.dictionary import output_dictionary as build

    return build(codes, run_type=run_type)


def compare_jobs(
    base_job: str,
    shock_job: str | None = None,
    *,
    store: str | Path | None = None,
    base_scenario: str = "Base",
    shock_scenario: str | None = None,
    step: int = 1,
    measures: Sequence[str] | None = None,
    products: Sequence[str] | None = None,
    change_metric: str = CHANGE_OVER_ABSOLUTE_BASE,
) -> Comparison:
    """Compare a base with a shock at one projection step (default 1, the valuation-date
    row): a case of the same job, or a scenario of another job (its base by default). Both
    jobs must have succeeded; changed inputs mark the comparison stale. `change_metric` (a key
    of `CHANGE_METRICS`) is what `Relative_Change` divides by; every row records it."""
    return _compare.compare_jobs(
        base_job,
        shock_job,
        store=store,
        base_scenario=base_scenario,
        shock_scenario=shock_scenario,
        step=step,
        measures=measures,
        products=products,
        change_metric=change_metric,
    )


def trace_amount(
    job_id: str,
    *,
    product: str,
    measure: str,
    step: int = 1,
    scenario: str = "Base",
    policy: str | None = None,
    visibility: str = "policy",
    top: int = 10,
    store: str | Path | None = None,
) -> Trace:
    """How one displayed amount was produced: its dictionary entry, formula, the tables its
    formulas look up and, with `visibility="policy"` and a per-policy-month file, its largest
    policy/month contributions and their sum. `visibility="aggregate"` shows no policy."""
    return _compare.trace(
        job_id,
        store=store,
        product=product,
        measure=measure,
        step=step,
        scenario=scenario,
        policy=policy,
        visibility=visibility,  # type: ignore[arg-type]
        top=top,
    )


def trace_run(
    folder: str | Path,
    *,
    product: str,
    measure: str,
    step: int | None = None,
    case: str = "Base",
    path: str | None = None,
    policy: str | None = None,
    visibility: str = "policy",
    top: int = 10,
) -> RunTrace:
    """How one amount of the finished run in `folder` was produced: its file, formula, the
    columns the formula reads, the tables with the digests the run recorded, and the largest
    policies behind it. `step` is the product's headline step unless given; a run on several
    economic paths needs `path`. What the parts leave over is `terms_gap` for the formula and
    `evidence.unresolved` for the policies. `visibility="aggregate"` shows no policy."""
    from avk.review.trace import trace_run as build

    return build(
        folder,
        product=product,
        measure=measure,
        step=step,
        case=case,
        path=path,
        policy=policy,
        visibility=visibility,
        top=top,
    )


def assumption_set(config: str | Path, *, root: str | Path | None = None) -> AssumptionSet:
    """The assumption tables a run file declares (policy data excluded) and their digest."""
    return _assumptions.assumption_set(config, root=root)


def approve_assumption_set(
    target: str | Path,
    *,
    by: str,
    products: Sequence[str],
    bases: Sequence[str],
    effective_from: date,
    effective_to: date | None = None,
    name: str | None = None,
    supersedes: str | None = None,
    note: str = "",
    register: str | Path | None = None,
    root: str | Path | None = None,
) -> Decision:
    """Approve a run file's assumption set (registered as the next version of `name`) or a
    registered set by digest, for products, bases and valuation dates. The register defaults
    to `AVK_APPROVALS`, else `./avk-approvals`."""
    return _governance.approve(
        target,
        by=by,
        products=products,
        bases=bases,
        effective_from=effective_from,
        effective_to=effective_to,
        name=name,
        supersedes=supersedes,
        note=note,
        register=register,
        root=root,
    )


def revoke_approval(
    decision_id: str,
    *,
    by: str,
    reason: str,
    effective: datetime | None = None,
    register: str | Path | None = None,
) -> Decision:
    """Revoke an approval from `effective` (default now); past runs keep their decision."""
    return _governance.revoke(
        decision_id, by=by, reason=reason, effective=effective, register=register
    )


def approval_status(
    target: str | Path,
    *,
    products: Sequence[str] | None = None,
    basis: str | None = None,
    valuation_date: date | None = None,
    at: datetime | None = None,
    register: str | Path | None = None,
    root: str | Path | None = None,
) -> ApprovalStatus:
    """A set's approval (run file or digest) as at `at`, for a scope when given."""
    return _governance.status(
        target,
        products=products,
        basis=basis,
        valuation_date=valuation_date,
        at=at,
        register=register,
        root=root,
    )


def approval_history(*, register: str | Path | None = None) -> list[Decision]:
    """Every recorded approval and revocation, in recording order."""
    return _governance.history(register)


def submit_governed_job(
    config: str | Path,
    *,
    basis: str | None,
    mode: str = "governed",
    register: str | Path | None = None,
    store: str | Path | None = None,
    root: str | Path | None = None,
    snapshot: str | Path | None = None,
    detach: bool = False,
    progress: Callable[[dict[str, Any]], None] | None = None,
    stale_after: float | None = None,
) -> GovernedJob:
    """Submit a job after checking its assumption set. `mode="governed"` refuses (with
    GovernanceError, before any job exists) a set without an approval in force for the
    run's products, `basis` and valuation date; `mode="research"` runs any set and labels
    the job `research` in its manifest."""
    return _governance.submit(
        config,
        basis=basis,
        mode=mode,  # type: ignore[arg-type]
        register=register,
        store=store,
        root=root,
        snapshot=snapshot,
        detach=detach,
        progress=progress,
        stale_after=stale_after,
    )


def job_governance(
    job_id: str, *, store: str | Path | None = None, register: str | Path | None = None
) -> JobGovernance:
    """A job's governance label at submission, its set's approval now, and whether the job
    read exactly that set."""
    return _governance.job_governance(job_id, store=store, register=register)


def replay_governed_job(
    snapshot: str | Path,
    *,
    store: str | Path | None = None,
    register: str | Path | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> GovernedReplay:
    """Replay a snapshot (never refused) with the original job's decision and the set's
    approval now."""
    return _governance.replay(snapshot, store=store, register=register, progress=progress)


def job_progress(job_id: str, *, store: str | Path | None = None) -> JobProgress:
    """A job's state, its latest attempt's run stage and the tables written so far."""
    return _report.job_progress(job_id, store=store)


def run_record(
    job_id: str,
    *,
    store: str | Path | None = None,
    register: str | Path | None = None,
    comparison: Comparison | None = None,
    trace: Trace | None = None,
) -> dict[str, Any]:
    """The redacted, shareable record of a finished job: manifest summary, verification,
    governance then and now, and an optional comparison and trace (no policy rows, paths
    or credentials)."""
    return _report.run_record(
        job_id, store=store, register=register, comparison=comparison, trace=trace
    )


def split_job(
    config: str | Path,
    *,
    store: str | Path | None = None,
    root: str | Path | None = None,
    blocks_per_shard: int = 8,
    paths_per_shard: int | None = None,
    stale_after: float | None = None,
    reuse: Sequence[str] = (),
) -> JobShards:
    """Validate a Valuation run file and create a job split into shards, projecting nothing.

    Each product's book is cut into ranges of `blocks_per_shard` logical blocks of 1,024
    policies, and its paths into ranges of `paths_per_shard` (default: every path at once).
    Run `work_job` in one or more processes, then `combine_job`.

    `reuse` names earlier split jobs of the store. A shard whose kernel would read exactly
    what one of their shards read takes that verified result instead of projecting."""
    return _jobs.split(
        config,
        store=store,
        root=root,
        blocks_per_shard=blocks_per_shard,
        paths_per_shard=paths_per_shard,
        stale_after=stale_after,
        reuse=reuse,
    )


def work_job(
    job_id: str,
    *,
    store: str | Path | None = None,
    processes: int = 1,
    shards: Sequence[str] | None = None,
    max_shards: int | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> JobShards:
    """Compute the shards of a split job that no other worker is computing; with
    `processes` above one, in that many local worker processes. `shards` restricts this
    worker to those shard IDs in that order; `max_shards` stops it after that many. A shard
    whose worker died is computed again; a second result is kept only if byte-identical."""
    return _jobs.work(
        job_id,
        store=store,
        processes=processes,
        shards=shards,
        limit=max_shards,
        progress=progress,
    )


def job_shards(job_id: str, *, store: str | Path | None = None) -> JobShards:
    """A split job's state and the state of each shard."""
    return _jobs.shards_status(job_id, store=store)


def combine_job(
    job_id: str,
    *,
    store: str | Path | None = None,
    qualification: str | Path | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> JobStatus:
    """Combine a split job's shards into its published, typed results: the bytes the job
    would have written in one process. Raises JobError, leaving the job queued, while a shard
    is missing, lost, conflicting or from an unqualified mixed environment; `qualification`
    names a record accepting mixed environments."""
    return _jobs.combine(job_id, store=store, qualification=qualification, progress=progress)


def finding_rules() -> abc.Mapping[str, str]:
    """The stable diagnostic codes and their meanings."""
    return RULES


period_status = _jobs.period_status
schedule_status = _jobs.schedule_status
advance_schedule = _jobs.advance_schedule
restate_period = _jobs.restate_period
retry_period = _jobs.retry_period
schedule_drift = _jobs.schedule_drift
Drift = _jobs.Drift
DriftMovement = _jobs.DriftMovement


Admission = _jobs.Admission
CapacityPlan = _jobs.CapacityPlan
GroupPlan = _jobs.GroupPlan
LaneLimits = _jobs.LaneLimits
QueueEntry = _jobs.QueueEntry
QueueEntryStatus = _jobs.QueueEntryStatus
QueueGroupStatus = _jobs.QueueGroupStatus
QueueLaneStatus = _jobs.QueueLaneStatus
QueueLanes = _jobs.QueueLanes
QueueLimits = _jobs.QueueLimits
QueueReport = _jobs.QueueReport
QueueStatus = _jobs.QueueStatus
admit = _jobs.admit
capacity_plan = _jobs.capacity_plan
enqueue = _jobs.enqueue
enqueue_job = _jobs.enqueue_job
queue_limits = _jobs.queue_limits
queue_report = _jobs.queue_report
queue_status = _jobs.queue_status
requeue = _jobs.requeue
set_capacity_plan = _jobs.set_capacity_plan
set_queue_limits = _jobs.set_queue_limits
work_queue = _jobs.work_queue


def import_fields(product: str) -> PolicyContract:
    """Describe each policy field and the source units and values AVK accepts."""
    return _policy_contract(product)


def read_policy_source(
    path: str | Path,
    options: SourceOptions = SourceOptions(),  # noqa: B008
) -> SourceTable:
    """Read a policy extract while preserving source row numbers and identifiers."""
    return _read_policy_source(path, options)


def propose_mapping(
    source: SourceTable, product: str, name: str = ""
) -> tuple[Mapping, tuple[Question, ...]]:
    """Propose column matches and return the decisions an actuary still needs to make."""
    return _propose_mapping(source, product, name)


def mapping_questions(source: SourceTable, mapping: Mapping) -> tuple[Question, ...]:
    """Check whether the extract and mapping leave any conversion decisions open."""
    return _mapping_questions(source, mapping)


def answer_mapping(mapping: Mapping, field: str, **changes: Any) -> Mapping:
    """Apply answers to one field and clear any earlier confirmation."""
    return _answer_mapping(mapping, field, **changes)


def confirm_mapping(mapping: Mapping, by: str, questions: Sequence[Question]) -> Mapping:
    """Record the person's confirmation after all mapping questions have been answered."""
    return _confirm_mapping(mapping, by, questions)


def rejected_policy_rows(source: SourceTable, mapping: Mapping, valuation_date: date) -> str:
    """Export source row numbers and reasons for review without exposing policy data."""
    from avk.onboarding.converting import convert

    rejected = convert(source, mapping, import_fields(mapping.product), valuation_date).rejected
    return rejected.select(rejected.columns[:2]).write_csv()
