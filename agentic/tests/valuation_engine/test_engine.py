"""valuation-engine against the real engine (plan sections 6.1, 9.1-9.3 and 12; P5, P6, P7, A6).

Marked `engine`: run one session at a time under the machine's engine lock, with a warm
kernel cache. The books are the 40-policy invented demo books (29 TERM and about 40 UNIT_LINKED
policies in force), so each run takes seconds. One workspace serves the whole module, so a run
computed by one test is deduplicated by the next, as it would be for real callers.

The comparisons use the parity tolerance classes of `avk.testing.parity` through
`analytics.parity_bridge`; nothing here relaxes a tolerance.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import avk.api
import polars as pl
import pytest

from avk_agents.analytics.parity_bridge import reproduces
from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.templates import TemplateRegistry
from avk_agents.config import Settings
from avk_agents.jobs.engine_identity import current_engine_build
from avk_agents.jobs.ingest import lineage
from avk_agents.jobs.limits import Limits
from avk_agents.jobs.queue import TERMINAL
from avk_agents.jobs.worker import EngineWorker
from avk_agents.mcp_servers.valuation_engine.evidence import aggregate_table, seriatim_table
from avk_agents.mcp_servers.valuation_engine.service import ValuationEngineService
from avk_agents.schemas.engine import (
    AocRequest,
    AocResult,
    AocStep,
    JobTicket,
    LadderResult,
    PolicyFilter,
    Predicate,
    RunSpec,
    ShockLadderRequest,
)
from avk_agents.schemas.plan import ApprovalRecord
from avk_agents.schemas.provenance import EvidenceItem, RunRef, sha256_hex
from avk_agents.schemas.tools import AnalyticResult, Principal, ToolError
from avk_agents.transforms.derive_shocked_curve import derive_shocked_curve

from .conftest import Templates, warm, workspace

pytestmark = pytest.mark.engine

COLD_ALLOWED = Limits().with_role("requester", allow_cold_compile=True)
AOC_STEPS = (
    AocStep(name="Data roll-forward", switch_to_closing=("valuation_date_and_policy_data",)),
    AocStep(name="Economic", switch_to_closing=("economic",)),
    AocStep(name="Demographic", switch_to_closing=("demographic",)),
)
REPRODUCED = ("bitwise", "within_tolerance")


@dataclass(frozen=True)
class Engine:
    settings: Settings
    build: EngineBuild
    templates: Templates

    def service(self, user: str = "alice", role: str = "requester") -> ValuationEngineService:
        principal = Principal(user_id=user, role=role)
        return ValuationEngineService(
            self.settings.with_principal(principal),
            principal,
            engine=self.build,
            cold_products=warm,
        )

    def worker(self, service: ValuationEngineService, **options: object) -> EngineWorker:
        return EngineWorker(
            self.settings,
            queue=service.queue,
            store=service.store,
            catalog=service.catalog,
            engine=self.build,
            limits=options.pop("limits", COLD_ALLOWED),  # type: ignore[arg-type]
            **options,  # type: ignore[arg-type]
        )

    def engine_jobs(self) -> int:
        folder = self.settings.engine_jobs / "jobs"
        return sum(1 for _ in folder.iterdir()) if folder.is_dir() else 0


@pytest.fixture(scope="module")
def engine(tmp_path_factory: pytest.TempPathFactory, demo_templates: Templates) -> Engine:
    settings = workspace(tmp_path_factory.mktemp("engine"), demo_templates)
    return Engine(settings, current_engine_build(settings), demo_templates)


def ticket(result: object) -> JobTicket:
    assert isinstance(result, JobTicket), result
    return result


def complete(
    engine: Engine,
    service: ValuationEngineService,
    submit: Callable[[str | None], object],
) -> JobTicket:
    """Submit; confirm with the requester's own approval when the job needs it; run it."""
    first = ticket(submit(None))
    if first.state == "awaiting_approval":
        record = service.issue_approval(first.spec_sha256 or "", "approve")
        assert isinstance(record, ApprovalRecord), record
        first = ticket(submit(record.approval_token))
    engine.worker(service).run_pending()
    status = service.get_job(first.job_id)
    assert not isinstance(status, ToolError) and status.state == "completed", status
    return first


def official(engine: Engine, product: str, kind: str) -> str:
    service = engine.service()
    spec = RunSpec(
        template_id=engine.templates.ids[product][kind], run_type="Valuation", product=product
    )
    done = complete(engine, service, lambda token: service.submit_run(spec, "official", token))
    return done.run_ids[0]


def table_file(service: ValuationEngineService, run_id: str, name: str) -> Path:
    return service.store.run_dir(run_id) / "original" / service.store.table(run_id, name).source


def compare(
    service: ValuationEngineService,
    product: str,
    candidate: tuple[str, str],
    golden: tuple[str, str],
    kind: Callable[[str, str], str] = aggregate_table,
) -> str:
    reference = service.store.table(golden[0], kind(product, golden[1]))
    outcome = reproduces(
        table_file(service, candidate[0], kind(product, candidate[1])),
        table_file(service, golden[0], kind(product, golden[1])),
        classes=reference.classes,
    )
    assert not outcome.errors, outcome.report
    return outcome.verdict


# One run: submit, deduplicate, evidence, sandbox -----------------------------------------------


def test_submit_run_deduplicates_and_ingests(engine: Engine) -> None:
    service = engine.service()
    spec = RunSpec(
        template_id=engine.templates.opening("TERM"), run_type="Valuation", product="TERM"
    )
    first = ticket(service.submit_run(spec, purpose="opening reserves"))
    assert first.state == "queued" and first.estimate.compute_class == "light"
    assert engine.worker(service).run_pending() == 1
    status = service.get_job(first.job_id)
    assert not isinstance(status, ToolError) and status.state == "completed"
    (run_id,) = first.run_ids
    assert [r.run_id for r in status.completed_runs] == [run_id]
    ref = service.get_run(run_id)
    assert isinstance(ref, RunRef)
    assert ref.engine_build == engine.build.wheel_sha256 and ref.products == ("TERM",)
    assert run_id == "run_" + (ref.spec_sha256 or "")[:16] and "TERM" in ref.kernel_identities
    assert lineage(service.store, run_id)["job_id"] == first.job_id
    # The same spec returns the same job, now completed, and runs nothing.
    again = ticket(service.submit_run(spec, purpose="opening reserves, again"))
    assert again.job_id == first.job_id and again.deduplicated and again.state == "completed"
    assert engine.worker(service).run_pending() == 0

    # Evidence from the stored run, and a sandboxed sum over it.
    items = service.get_cashflow_vectors(run_id, ["CASHFLOWS_BE_RESERVES_BE"], steps=(1, 12))
    assert isinstance(items, list)
    (vector,) = items
    assert isinstance(vector, EvidenceItem) and vector.vector is not None
    assert len(vector.vector) == 12 and vector.provenance.run_ids == (run_id,)
    script = "(values,) = inputs.values()\noutputs['first_year'] = sum(values)\n"
    result = service.run_sandboxed_script(script, [vector.evidence_id], purpose="first-year sum")
    assert isinstance(result, AnalyticResult), result
    (total,) = result.evidence
    # The sandbox adds the twelve values in step order, as Python's sum does here.
    assert total.value == sum(v for v in vector.vector if v is not None)
    assert result.function == f"sandbox:{sha256_hex(script.encode())}"
    assert total.provenance.parents == (vector.evidence_id,)
    assert total.provenance.run_ids == (run_id,)


# Cancel and timeout (G-8) ----------------------------------------------------------------------


def wait_for(condition: Callable[[], bool], seconds: float = 180.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out waiting"
        time.sleep(0.1)


def test_cancel_stops_the_run_and_quarantines_it(engine: Engine) -> None:
    service = engine.service()
    spec = RunSpec(
        template_id=engine.templates.opening("TERM"),
        run_type="Valuation",
        product="TERM",
        output_detail="aggregate",
    )
    job = ticket(service.submit_run(spec, purpose="to be cancelled"))
    (run_id,) = job.run_ids
    worker = engine.worker(service, cancel_grace_seconds=5.0)
    worker.start(interval=0.2)

    def writes() -> bool:
        """Whether the run has a folder in the engine's store: before that, nothing is put aside."""
        started = service.queue.run(job.job_id, 0).engine_job_id
        jobs = engine.settings.engine_jobs / "jobs"
        return started is not None and any((jobs / started / "attempts").glob("*"))

    try:
        wait_for(writes)
        service.cancel_job(job.job_id)
        wait_for(lambda: service.queue.get(job.job_id).state in TERMINAL)  # type: ignore[union-attr]
    finally:
        worker.stop()
    status = service.get_job(job.job_id)
    assert not isinstance(status, ToolError) and status.state == "cancelled"
    row = service.queue.run(job.job_id, 0)
    assert row.state == "cancelled" and row.error == "cancelled by request"
    assert not service.store.exists(run_id) and status.completed_runs == ()
    assert row.quarantine is not None
    assert (Path(row.quarantine) / "QUARANTINED.txt").is_file()
    if row.engine_job_id is not None:
        engine_status = avk.api.job_status(row.engine_job_id, store=engine.settings.engine_jobs)
        assert engine_status.terminal and engine_status.state != "succeeded"
    # A cancelled spec may be submitted again: a new attempt runs from scratch.
    retry = ticket(service.submit_run(spec, purpose="after the cancel"))
    assert retry.job_id != job.job_id and retry.state == "queued"
    assert engine.worker(service).run_pending() == 1
    assert service.store.exists(run_id)


def test_hard_timeout_cancels_the_run(engine: Engine) -> None:
    service = engine.service()
    spec = RunSpec(
        template_id=engine.templates.closing("TERM"),
        run_type="Valuation",
        product="TERM",
        output_detail="aggregate",
    )
    job = ticket(service.submit_run(spec, purpose="to time out"))
    # A warm run of 40 policies can end within a second: the first look at the clock stops it.
    tight = COLD_ALLOWED.with_role("requester", hard_timeout_seconds=0.0)
    worker = engine.worker(service, limits=tight, cancel_grace_seconds=5.0, poll_seconds=0.01)
    assert worker.run_pending() == 1
    status = service.get_job(job.job_id)
    assert not isinstance(status, ToolError) and status.state == "timed_out"
    row = service.queue.run(job.job_id, 0)
    assert row.state == "timed_out" and row.error is not None and row.error.startswith("G-8")
    assert not service.store.exists(job.run_ids[0])


# Analysis of change ------------------------------------------------------------------------------


def check_aoc(result: AocResult, steps: int) -> None:
    assert [s.index for s in result.steps] == list(range(steps + 1))
    assert result.steps[-1].switched == (
        "valuation_date_and_policy_data",
        "economic",
        "demographic",
    )
    for measure in result.measures:
        values = [v.value for v in measure.values]
        assert len(values) == steps + 1 and all(v is not None for v in values)
        check = measure.telescoping
        # The movements add up to closing - opening; the residual is exactly rounded.
        assert check.telescopes and abs(check.residual) <= check.allowed
        assert check.opening == values[0] and check.closing == values[-1]
        assert len(measure.movements) == steps
        for k, movement in enumerate(measure.movements, start=1):
            assert movement.value == values[k] - values[k - 1]  # type: ignore[operator]
        assert measure.primary_driver in {s.name for s in result.steps[1:]}
        assert measure.expected_rollforward is not None
        assert measure.elapsed_months == 6
    assert result.reproduced, result.reproduction
    assert {r.role for r in result.reproduction} == {"opening", "closing"}
    assert all(r.verdict in REPRODUCED for r in result.reproduction)


def test_native_aoc_on_term(engine: Engine) -> None:
    service = engine.service()
    request = AocRequest(
        opening_template_id=engine.templates.opening("TERM"),
        closing_template_id=engine.templates.closing("TERM"),
        steps=AOC_STEPS,
    )
    waiting = ticket(service.submit_aoc(request, purpose="H1 2026 movement"))
    # Derived inputs: the requester must confirm. Without a token nothing runs (P5).
    assert waiting.state == "awaiting_approval" and waiting.kind == "aoc"
    before = engine.engine_jobs()
    assert engine.worker(service).run_pending() == 0 and engine.engine_jobs() == before
    assert service.get_aoc_result(waiting.job_id).code == "unavailable"  # type: ignore[union-attr]
    job = complete(engine, service, lambda t: service.submit_aoc(request, "H1 2026 movement", t))
    assert job.job_id == waiting.job_id
    result = service.get_aoc_result(job.job_id)
    assert isinstance(result, AocResult), result
    assert result.mechanism == "native_cases" and result.product == "TERM"
    assert [s.case for s in result.steps] == ["S0", "S1", "S2", "Base"]
    assert len({s.run_id for s in result.steps}) == 1  # one Sensitivities run
    check_aoc(result, 3)
    # A6: case S0 reproduces the official opening run, the chain's Base the official closing.
    opening = {r.role: r for r in result.reproduction}["opening"]
    assert opening.candidate_case == "S0"
    assert opening.official_run_id == result.official_opening_run_id
    assert set(opening.tables) == {"TERM_Base_aggregate_output", "TERM_Base_seriatim_output"}
    # Every input group that moved has a non-zero movement in the reserve.
    reserve = {m.column: m for m in result.measures}["CASHFLOWS_BE_RESERVES_BE"]
    assert all(m.value != 0 for m in reserve.movements)


def test_chained_aoc_on_unit_linked(engine: Engine) -> None:
    service = engine.service()
    request = AocRequest(
        opening_template_id=engine.templates.opening("UNIT_LINKED"),
        closing_template_id=engine.templates.closing("UNIT_LINKED"),
        steps=AOC_STEPS,
    )
    job = complete(engine, service, lambda t: service.submit_aoc(request, "H2 2025 movement", t))
    result = service.get_aoc_result(job.job_id)
    assert isinstance(result, AocResult), result
    assert result.mechanism == "chained_valuations"
    assert [s.case for s in result.steps] == ["Base"] * 4
    # S0 is the official opening computation and S3 the official closing one: one run each.
    assert result.steps[0].run_id == result.official_opening_run_id
    assert result.steps[-1].run_id == result.official_closing_run_id
    assert len({s.run_id for s in result.steps}) == 4
    check_aoc(result, 3)
    assert all(r.verdict == "bitwise" for r in result.reproduction)
    lineage_s1 = lineage(service.store, result.steps[1].run_id)
    assert lineage_s1["role"] == "step" and lineage_s1["job_id"] == job.job_id
    ref = service.get_run(result.steps[1].run_id)
    assert isinstance(ref, RunRef) and ref.parent_run_ids
    # One lineage for the chain and both official runs (A8); each run names its template.
    refs = [service.get_run(s.run_id) for s in result.steps]
    assert {r.template_lineage for r in refs if isinstance(r, RunRef)} == {
        "unit-linked-demo40-s209"
    }
    assert ref.template_id == engine.templates.closing("UNIT_LINKED")
    opening_ref = service.get_run(result.official_opening_run_id)
    assert isinstance(opening_ref, RunRef)
    assert opening_ref.template_id == engine.templates.opening("UNIT_LINKED")


# Shock ladders and the derived curve -----------------------------------------------------------


def check_ladder(result: LadderResult, magnitudes: list[float]) -> None:
    assert [p.magnitude for p in result.points] == magnitudes
    base = result.points[0]
    for point in result.points[1:]:
        assert len(point.values) == len(result.columns)
        assert any(p.value != b.value for p, b in zip(point.values, base.values, strict=True))


def test_native_interest_ladder_matches_the_derived_curve(engine: Engine) -> None:
    service = engine.service()
    base = RunSpec(
        template_id=engine.templates.opening("TERM"), run_type="Valuation", product="TERM"
    )
    request = ShockLadderRequest(base=base, risk="interest", magnitudes=(-0.01, 0.01))
    job = complete(engine, service, lambda t: service.submit_shock_ladder(request, "rates", t))
    ladder = service.get_ladder_result(job.job_id)
    assert isinstance(ladder, LadderResult), ladder
    assert ladder.mechanism == "native_cases"
    check_ladder(ladder, [0.0, -0.01, 0.01])
    (ladder_run,) = job.run_ids
    # The same +1% shock as a derived curve in a plain Valuation run.
    record = TemplateRegistry(engine.settings.templates).get(base.template_id)
    curve = TemplateRegistry(engine.settings.templates).input_path(record, "interest_rates")
    artefact = derive_shocked_curve(service.artefacts, curve, product="TERM", additive=0.01)
    spec = base.model_copy(update={"replacements": {"interest_rates": artefact.artefact_id}})
    derived = complete(engine, service, lambda t: service.submit_run(spec, "derived curve", t))
    assert service.artefacts.get(artefact.artefact_id).approval == "approved"  # G-5
    (derived_run,) = derived.run_ids
    for kind in (aggregate_table, seriatim_table):
        verdict = compare(
            service, "TERM", (ladder_run, "interest up 0.01"), (derived_run, "Base"), kind
        )
        assert verdict == "bitwise", kind


def test_derived_curve_ladder_on_unit_linked(engine: Engine) -> None:
    service = engine.service()
    base = RunSpec(
        template_id=engine.templates.opening("UNIT_LINKED"),
        run_type="Valuation",
        product="UNIT_LINKED",
    )
    request = ShockLadderRequest(base=base, risk="interest", magnitudes=(0.01,))
    job = complete(engine, service, lambda t: service.submit_shock_ladder(request, "rates", t))
    ladder = service.get_ladder_result(job.job_id)
    assert isinstance(ladder, LadderResult), ladder
    assert ladder.mechanism == "derived_curve_valuations"
    check_ladder(ladder, [0.0, 0.01])
    shocked = ladder.points[1]
    assert shocked.artefact_id is not None and shocked.case == "Base"
    assert service.artefacts.get(shocked.artefact_id).parameters["additive"] == 0.01
    # The base point is the official opening run.
    assert ladder.points[0].run_id == official(engine, "UNIT_LINKED", "opening")


# Cohort rerun ------------------------------------------------------------------------------------


def test_cohort_rerun_reproduces_the_official_rows(engine: Engine, tmp_path: Path) -> None:
    service = engine.service()
    opening_run = official(engine, "TERM", "opening")
    cohort = PolicyFilter(predicates=(Predicate(field="Gender", op="eq", values=("F",)),))
    spec = RunSpec(
        template_id=engine.templates.opening("TERM"),
        run_type="Valuation",
        product="TERM",
        policy_filter=cohort,
    )
    job = complete(engine, service, lambda t: service.submit_cohort_rerun(spec, "female lives", t))
    (cohort_run,) = job.run_ids
    # The official seriatim rows of the same policies, as written (text, in writer order).
    resolved = service.builder.resolve(spec).run
    assert resolved is not None and resolved.run_id(engine.build.wheel_sha256) == cohort_run
    (tape_id,) = resolved.artefacts
    tape = service.artefacts.path(tape_id)
    numbers = pl.read_csv(tape, infer_schema=False)["Policy Number"].to_list()
    rows = pl.read_csv(
        table_file(service, opening_run, seriatim_table("TERM", "Base")), infer_schema=False
    )
    expected = tmp_path / "expected.csv"
    rows.filter(pl.col("Policy_Number").is_in(numbers)).write_csv(expected)
    golden = service.store.table(opening_run, seriatim_table("TERM", "Base"))
    outcome = reproduces(
        table_file(service, cohort_run, seriatim_table("TERM", "Base")),
        expected,
        classes=golden.classes,
    )
    assert outcome.verdict in REPRODUCED, outcome.report
    assert 0 < len(numbers) < 29
