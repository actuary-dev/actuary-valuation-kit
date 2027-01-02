"""The agent service's HTTP API and its pages (WP8; interfaces.md section 7).

`create_app(settings)` serves the endpoints of interfaces.md section 7 over the `Wiring` and a
`ThreadManager`: questions run as background graph tasks, `/events` streams them as
server-sent events (JSON without `Accept: text/event-stream`), and the read-only data
endpoints call the MCP servers as the caller, so entitlements and redaction are the servers'
own. Identity comes from `X-AVK-User` and `X-AVK-Role` (a development identity; the products
the caller may see are `Settings.principal`'s). `GET /` serves the Studio's pages from `static`.

A tool error keeps its `ToolError` body with an HTTP status from its code; a refused thread
operation answers `{"message": ...}` with 403, 404, 409 or 422.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol

from fastapi import FastAPI, Header, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from avk_agents.agents.gateway import ToolCallFailed, validate
from avk_agents.agents.models import ModelFactory
from avk_agents.agents.nodes.compute import REVIEWER_ROLES
from avk_agents.agents.nodes.scope import read_runs
from avk_agents.agents.tools import DATA, DOCS, ENGINE
from avk_agents.config import Settings
from avk_agents.evals import datasets
from avk_agents.evals.experiments import ExperimentStore
from avk_agents.governance.render import appendix_row, format_value
from avk_agents.governance.reviews import open_review_store
from avk_agents.jobs.limits import Limits
from avk_agents.schemas.data import Waterfall
from avk_agents.schemas.decisions import DecisionReceipt, DecisionView
from avk_agents.schemas.docs import Passage
from avk_agents.schemas.engine import CapabilityMatrix
from avk_agents.schemas.experiments import (
    OPTIONS,
    ExperimentCatalog,
    ExperimentDetail,
    ExperimentRequest,
    ExperimentSummary,
)
from avk_agents.schemas.online import DEFAULT_ONLINE_WINDOW, OnlineQueue, OnlineScores
from avk_agents.schemas.plan import AnswerRecord, EvidenceAppendixRow
from avk_agents.schemas.provenance import EvidenceItem, RunRef, SavedRunRef
from avk_agents.schemas.review import ReviewQueue, ReviewRecord, ReviewRequest
from avk_agents.schemas.service import (
    AskRequest,
    JobView,
    PendingInterrupt,
    ResumeRequest,
    RevokeRequest,
    ServiceInfo,
    StudioRuns,
    ThreadEvent,
    ThreadSummary,
    ThreadView,
)
from avk_agents.schemas.tools import ComparisonResult, Principal, RunDescription, ToolError
from avk_agents.schemas.tuning import TuningView

from .explorer import BasesView, Explorer, LaddersView, MovementView, is_valuation
from .identity import PREFIX, People
from .online import score_rates
from .reviews import STATUS_OF_REFUSAL, ReviewDesk, ReviewRefused
from .storage import EntitledReads
from .threads import ThreadError, ThreadManager, job_views
from .tuning import tuning_view
from .wiring import ServiceGateway, Transport, Wiring, acting_as

VERSION = "0.0.1"
ROLES = frozenset({"viewer", "requester", "reviewer", "admin"})
STATUS_OF_CODE = {
    "not_found": 404,
    "invalid_argument": 422,
    "not_entitled": 403,
    "capability": 422,
    "guardrail": 429,
    "approval_required": 403,
    "approval_invalid": 403,
    "sql_refused": 422,
    "engine_config": 422,
    "engine_input": 422,
    "engine_failed": 502,
    "timeout": 504,
    "unavailable": 503,
    "internal": 500,
}


# Development identity (interfaces.md section 7); module level, so FastAPI resolves them.
User = Annotated[str | None, Header(alias="X-AVK-User")]
Role = Annotated[str | None, Header(alias="X-AVK-Role")]


class EvidenceDetail(BaseModel):
    item: EvidenceItem
    appendix: EvidenceAppendixRow


class CompareRequest(BaseModel):
    run_a: str
    run_b: str
    measures: list[str]
    group_by: list[str] = []


class Finished(Protocol):
    """The finished runs of the Studio around the service (`assistant.finished`)."""

    async def watch(self) -> None: ...
    async def refresh(self) -> StudioRuns: ...


class ToolFailure(Exception):
    def __init__(self, error: ToolError) -> None:
        super().__init__(error.message)
        self.error = error


def create_app(
    settings: Settings,
    *,
    transport: Transport = "in_process",
    worker: bool = True,
    static: Path | None = None,
    tools: ServiceGateway | None = None,
    models: ModelFactory | None = None,
    start_threads: bool = True,
    finished: Finished | None = None,
) -> FastAPI:
    """The service app; its lifespan opens the wiring and resumes interrupted threads.

    `tools` replaces the MCP servers (the tests serve the fake world through it); `models`
    replaces the configured model factory (the fixture recorder scripts an advisory critic).
    `finished` keeps the runs of the Studio around the service readable for the agents.
    """
    wiring = Wiring(settings, transport=transport, worker=worker, tools=tools, models=models)
    threads = ThreadManager(wiring, online_evaluation=True)
    experiments = ExperimentStore(settings)
    experiment_tasks: set[asyncio.Task[ExperimentDetail]] = set()
    experiment_slot = asyncio.Semaphore(1)
    desk = ReviewDesk(
        lambda: open_review_store(settings),  # the workspace file, or Postgres (WP21)
        lambda: wiring.ledger.answers(),
        wiring.ledger.online_scores,
    )

    async def studio() -> StudioRuns:
        return await finished.refresh() if finished else StudioRuns()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        watching = asyncio.create_task(finished.watch()) if finished else None
        try:
            if start_threads:
                await threads.start()
            else:
                await wiring.start()
            yield
        finally:
            if watching:
                watching.cancel()
            if experiment_tasks:
                await asyncio.gather(*experiment_tasks, return_exceptions=True)
            await threads.close()
            await wiring.close()
            desk.close()

    app = FastAPI(title="AVK agent service", version=VERSION, lifespan=lifespan)
    # Answers are read by entitlement on Postgres (row-level security; WP18).
    app.add_middleware(EntitledReads, products=settings.principal.products)
    app.state.wiring = wiring
    app.state.threads = threads
    app.state.reviews = desk

    def caller(user: str | None, role: str | None) -> Principal:
        default = settings.principal
        return Principal.model_validate(
            {
                "user_id": (user or default.user_id)[:64],
                "role": role if role in ROLES else default.role,
                "products": default.products,
                "legal_entities": default.legal_entities,
            }
        )

    async def tool(principal: Principal, server: str, name: str, **arguments: Any) -> Any:
        payload = {key: value for key, value in arguments.items() if value is not None}
        with acting_as(principal):
            try:
                data = await wiring.gateway.call(server, name, payload)
                return validate(server, name, data)
            except ToolCallFailed as failed:
                raise ToolFailure(failed.error) from failed

    @app.exception_handler(ToolFailure)
    async def tool_failure(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, ToolFailure)
        status = STATUS_OF_CODE.get(exc.error.code, 500)
        return JSONResponse(exc.error.model_dump(mode="json"), status_code=status)

    @app.exception_handler(ThreadError)
    async def thread_error(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, ThreadError)
        return JSONResponse({"message": exc.message}, status_code=exc.status)

    @app.exception_handler(ValidationError)
    async def invalid(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"message": "The request does not fit the contract."}, 422)

    # Service and threads ------------------------------------------------------------------

    @app.get("/api/tuning", response_model=TuningView)
    def tuning() -> TuningView:
        services = wiring.gateway.services_for(settings.principal) or {}
        engine = services.get(ENGINE)
        nodes = tuple(threads.graph.builder.nodes) if threads.graph is not None else None
        return tuning_view(threads.runtime, engine.limits if engine else Limits(), nodes=nodes)

    @app.get("/api/experiments", response_model=ExperimentCatalog)
    def list_experiments() -> ExperimentCatalog:
        subsets = {
            f"dataset.{name}": tuple(
                item.id for item in datasets.examples(name) if "world" in item.expect
            )
            for name in ("golden", "adversarial")
            if (datasets.DATASETS / f"{name}.yaml").is_file()
        }
        return ExperimentCatalog(
            experiments=experiments.list(),
            settings=tuple(
                option.model_copy(update={"choices": subsets.get(key, ())})
                for key, option in OPTIONS.items()
                if option.kind != "subset" or key in subsets
            ),
        )

    @app.get("/api/experiments/{id}", response_model=ExperimentDetail)
    def get_experiment(id: str) -> ExperimentDetail:
        detail = experiments.get(id)
        if detail is None:
            raise ThreadError(404, "Experiment not found")
        return detail

    @app.post("/api/experiments", response_model=ExperimentSummary, status_code=202)
    async def start_experiment(
        body: ExperimentRequest, x_user: User = None, x_role: Role = None
    ) -> ExperimentSummary:
        if caller(x_user, x_role).role != "admin":
            raise ThreadError(403, "An admin must start the experiment")
        files = {file.filename: file.text for file in body.prompt_files}
        if len(files) != len(body.prompt_files):
            raise ThreadError(422, "Prompt filenames must be unique")
        try:
            experiment = await asyncio.to_thread(experiments.prepare, body.spec, files)
        except ValueError as error:
            raise ThreadError(422, str(error)) from error

        async def run() -> ExperimentDetail:
            async with experiment_slot:
                return await asyncio.to_thread(experiments.run, experiment)

        task = asyncio.create_task(run())
        experiment_tasks.add(task)
        task.add_done_callback(experiment_tasks.discard)
        return experiment.detail.summary

    @app.get("/api/info", response_model=ServiceInfo)
    async def info(x_user: User = None, x_role: Role = None) -> ServiceInfo:
        from avk.api import version as engine_version

        from avk_agents.catalog.run_store import RunStore

        principal = caller(x_user, x_role)
        services = wiring.gateway.services_for(settings.principal) or {}
        engine = services.get(ENGINE)
        capabilities = await tool(principal, ENGINE, "describe_capabilities")
        return ServiceInfo(
            workspace_id=threads.workspace_id,
            version=VERSION,
            engine_version=engine_version(),
            engine_build=engine.engine.wheel_sha256 if engine is not None else None,
            model_provider=settings.model_provider,
            models=dict(settings.models),
            servers=wiring.server_info(),
            runs=len(RunStore(settings.runstore).run_ids()),
            capabilities=capabilities if isinstance(capabilities, CapabilityMatrix) else None,
            user=principal.model_dump(mode="json"),
        )

    @app.get("/api/threads", response_model=list[ThreadSummary])
    async def list_threads() -> list[ThreadSummary]:
        return threads.summaries()

    @app.post("/api/threads", response_model=ThreadSummary)
    async def ask(body: AskRequest, x_user: User = None, x_role: Role = None) -> ThreadSummary:
        await studio()
        return await threads.ask(body, caller(x_user, x_role))

    @app.get("/api/threads/{thread_id}", response_model=ThreadView)
    async def thread(thread_id: str, x_user: User = None, x_role: Role = None) -> ThreadView:
        return await threads.view(thread_id, caller(x_user, x_role).role)

    @app.get("/api/threads/{thread_id}/events", response_model=list[ThreadEvent])
    async def events(
        thread_id: str,
        request: Request,
        after: int = 0,
        x_user: User = None,
        x_role: Role = None,
    ) -> list[ThreadEvent] | Response:
        role = caller(x_user, x_role).role
        if "text/event-stream" not in request.headers.get("accept", ""):
            return list(await threads.events(thread_id, after, role))
        await threads.visible_state(thread_id, role)  # 404 before the stream starts

        async def frames() -> AsyncIterator[str]:
            yield "retry: 1000\n\n"
            async for event in threads.stream(thread_id, after, role):
                if await request.is_disconnected():
                    return
                yield f"id: {event.seq}\nevent: {event.kind}\ndata: {event.model_dump_json()}\n\n"

        return StreamingResponse(
            frames(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/threads/{thread_id}/resume", response_model=ThreadSummary)
    async def resume(
        thread_id: str, body: ResumeRequest, x_user: User = None, x_role: Role = None
    ) -> ThreadSummary:
        return await threads.resume(thread_id, body, caller(x_user, x_role))

    @app.get("/api/interrupts", response_model=list[PendingInterrupt])
    async def interrupts(x_user: User = None, x_role: Role = None) -> list[PendingInterrupt]:
        return await threads.inbox(caller(x_user, x_role).role)

    @app.get("/api/answers", response_model=list[AnswerRecord])
    async def answers() -> list[AnswerRecord]:
        found = [a for a in wiring.ledger.answers() if await threads.answer_readable(a)]
        return sorted(found, key=lambda record: record.created_at, reverse=True)

    @app.get("/api/answers/{answer_id}", response_model=AnswerRecord)
    async def answer(answer_id: str) -> AnswerRecord:
        found = next((a for a in wiring.ledger.answers() if a.answer_id == answer_id), None)
        if found is None or not await threads.answer_readable(found):
            raise ThreadError(404, "No released answer has this id.")
        return found

    # Decisions ----------------------------------------------------------------------------

    @app.get("/api/decisions/{decision_id}", response_model=DecisionView)
    async def decision(decision_id: str, x_user: User = None, x_role: Role = None) -> DecisionView:
        """A signed decision and its revocations: a release, or the engine's own."""
        principal = caller(x_user, x_role)
        found: DecisionView = threads.release_decision(decision_id, principal) or await tool(
            principal, ENGINE, "get_decision", decision_id=decision_id
        )
        return found

    @app.post("/api/decisions/{decision_id}/revoke", response_model=DecisionReceipt)
    async def revoke(
        decision_id: str, body: RevokeRequest, x_user: User = None, x_role: Role = None
    ) -> DecisionReceipt:
        """Withdraw a decision with a new receipt (a reviewer or an admin)."""
        principal = caller(x_user, x_role)
        if threads.release_decision(decision_id, principal) is None:
            engine: DecisionReceipt = await tool(
                principal, ENGINE, "revoke_decision", decision_id=decision_id, note=body.note
            )
            return engine
        if principal.role not in REVIEWER_ROLES:
            raise ThreadError(403, "Only a reviewer can withdraw a decision.")
        receipt = wiring.decisions.revoke(
            decision_id, principal.user_id, body.note, role=principal.role
        )
        if receipt is None:
            raise ThreadError(422, "This decision cannot be withdrawn.")
        return receipt

    # Reviews (WP14; plan 8.5, 11 M1 and 14) ------------------------------------------------

    @app.get("/api/reviews/queue", response_model=ReviewQueue)
    async def review_queue() -> ReviewQueue:
        """Unreviewed answers, then the annotation queue, then reviewed answers (plan 14)."""
        return desk.queue()

    def require_online_reviewer(user: str | None, role: str | None) -> None:
        if caller(user, role).role not in ("reviewer", "admin"):
            raise ThreadError(403, "Online evaluation is available to reviewers and admins.")

    @app.get("/api/online/scores", response_model=OnlineScores)
    def online_scores(
        window: Annotated[int, Query(ge=1, le=10_000)] = DEFAULT_ONLINE_WINDOW,
        x_user: User = None,
        x_role: Role = None,
    ) -> OnlineScores:
        require_online_reviewer(x_user, x_role)
        return score_rates(wiring.ledger.online_scores(), window)

    @app.get("/api/online/queue", response_model=OnlineQueue)
    def online_queue(x_user: User = None, x_role: Role = None) -> OnlineQueue:
        require_online_reviewer(x_user, x_role)
        return desk.online_queue()

    @app.get("/api/reviews", response_model=list[ReviewRecord])
    async def reviews(answer_id: str | None = None) -> list[ReviewRecord]:
        """Review records in append order, superseded ones included (plan 8.5)."""
        return desk.history(answer_id)

    @app.post("/api/reviews", response_model=ReviewRecord, status_code=201)
    async def review(body: ReviewRequest, x_user: User = None, x_role: Role = None) -> ReviewRecord:
        """Record a review: reviewer role only, never the requester, at the read digest."""
        try:
            return desk.submit(body, caller(x_user, x_role))
        except ReviewRefused as refused:
            raise ThreadError(STATUS_OF_REFUSAL[refused.code], refused.message) from refused

    @app.get("/api/evidence/{evidence_id}", response_model=EvidenceDetail)
    async def evidence(
        evidence_id: str, thread_id: str | None = None, x_user: User = None, x_role: Role = None
    ) -> EvidenceDetail:
        principal = caller(x_user, x_role)
        if thread_id is None:
            item: EvidenceItem | None = await tool(
                principal, DATA, "get_evidence", evidence_id=evidence_id
            )
        else:
            item = await threads.evidence(thread_id, evidence_id, principal.role)
        if item is None:
            raise ThreadError(404, "No evidence with this id in the requested source.")
        with acting_as(principal):
            refs = await read_runs(wiring.gateway, item.provenance.run_ids)
        if refs is None or not all(principal.may_see(p) for r in refs.values() for p in r.products):
            raise ThreadError(404, "No evidence with this id in the requested source.")
        fmt = {"currency": "money", "fraction": "pct", "ratio": "ratio", "count": "count"}
        formatted = ""
        if item.shape == "scalar" and item.value is not None:
            try:
                formatted = format_value(item, fmt.get(item.unit, "raw"))
            except ValueError:
                formatted = format_value(item, "raw")
        return EvidenceDetail(item=item, appendix=appendix_row(item, formatted, runs=refs))

    # Runs, measures and documents (the read-only data servers) ------------------------------

    @app.get("/api/runs", response_model=list[RunRef | SavedRunRef])
    async def runs(
        product: str | None = None,
        run_type: str | None = None,
        valuation_date_from: str | None = None,
        valuation_date_to: str | None = None,
        template_id: str | None = None,
        kind: Literal["engine_run", "saved_reference"] | None = None,
        limit: int = 50,
        x_user: User = None,
        x_role: Role = None,
    ) -> Any:
        await studio()
        return await tool(
            caller(x_user, x_role),
            DATA,
            "list_runs",
            product=product,
            run_type=run_type,
            valuation_date_from=valuation_date_from,
            valuation_date_to=valuation_date_to,
            template_id=template_id,
            kind=kind,
            limit=limit,
        )

    @app.get("/api/studio-runs", response_model=StudioRuns)
    async def studio_runs() -> StudioRuns:
        return await studio()

    @app.get("/api/runs/{run_id}", response_model=RunDescription)
    async def run(run_id: str, x_user: User = None, x_role: Role = None) -> Any:
        return await tool(caller(x_user, x_role), DATA, "describe_run", run_id=run_id)

    @app.get("/api/runs/{run_id}/measures/{measure}", response_model=list[EvidenceItem])
    async def run_measure(
        run_id: str,
        measure: str,
        group_by: Annotated[list[str] | None, Query()] = None,
        case: str = "Base",
        x_user: User = None,
        x_role: Role = None,
    ) -> Any:
        return await tool(
            caller(x_user, x_role),
            DATA,
            "get_measure",
            run_id=run_id,
            measure=measure,
            group_by=group_by or None,
            case=case,
        )

    @app.get("/api/runs/{run_id}/rollforward", response_model=Waterfall)
    async def rollforward(
        run_id: str, balance: str = "csm", x_user: User = None, x_role: Role = None
    ) -> Any:
        return await tool(
            caller(x_user, x_role), DATA, "get_rollforward", run_id=run_id, balance=balance
        )

    @app.post("/api/compare", response_model=ComparisonResult)
    async def compare(body: CompareRequest, x_user: User = None, x_role: Role = None) -> Any:
        return await tool(
            caller(x_user, x_role),
            DATA,
            "compare_runs",
            run_a=body.run_a,
            run_b=body.run_b,
            measures=body.measures,
            group_by=body.group_by or None,
        )

    @app.get("/api/measures")
    async def measures(product: str | None = None, x_user: User = None, x_role: Role = None) -> Any:
        return await tool(caller(x_user, x_role), DATA, "list_measures", product=product)

    def explorer(product: str, user: str | None, role: str | None) -> Explorer:
        principal = caller(user, role)
        if not principal.may_see(product):
            raise ThreadError(403, "The selected product is outside your scope.")

        async def read(server: str, name: str, **arguments: Any) -> Any:
            try:
                return await tool(principal, server, name, **arguments)
            except ToolFailure as failure:
                if name != "list_runs" and failure.error.code in {
                    "not_found",
                    "capability",
                    "invalid_argument",
                }:
                    return None
                raise

        return Explorer(read)

    async def valuation_pair(
        views: Explorer, product: str, run_a: str, run_b: str
    ) -> tuple[list[RunRef], RunRef, RunRef]:
        runs = await views.runs(product)
        found = {run.run_id: run for run in runs if is_valuation(run)}
        if run_a not in found or run_b not in found:
            raise ThreadError(404, "Select two accessible valuations for the product.")
        return runs, found[run_a], found[run_b]

    @app.get("/api/views/bases", response_model=BasesView)
    async def bases_view(
        product: str, run_a: str, run_b: str, x_user: User = None, x_role: Role = None
    ) -> BasesView:
        """Compare registry measures for the selected valuation pair (plan sections 9 and 12)."""
        views = explorer(product, x_user, x_role)
        runs, a, b = await valuation_pair(views, product, run_a, run_b)
        return await views.bases(product, runs, a, b)

    @app.get("/api/views/ladders", response_model=LaddersView)
    async def ladders_view(product: str, x_user: User = None, x_role: Role = None) -> LaddersView:
        """Read available shock ladders and official scenarios (plan sections 9.3 and 12)."""
        return await explorer(product, x_user, x_role).ladders(product)

    @app.get("/api/views/movement", response_model=MovementView)
    async def movement_view(
        product: str, run_a: str, run_b: str, x_user: User = None, x_role: Role = None
    ) -> MovementView:
        """Read the existing chains and roll-forwards for the pair (plan sections 9.1 and 12)."""
        views = explorer(product, x_user, x_role)
        runs, a, b = await valuation_pair(views, product, run_a, run_b)
        return await views.movement(product, runs, a, b)

    @app.get("/api/capabilities", response_model=CapabilityMatrix)
    async def capabilities(x_user: User = None, x_role: Role = None) -> Any:
        return await tool(caller(x_user, x_role), ENGINE, "describe_capabilities")

    @app.get("/api/jobs", response_model=list[JobView])
    async def jobs(x_user: User = None, x_role: Role = None) -> list[JobView]:
        statuses = await tool(caller(x_user, x_role), ENGINE, "list_jobs", limit=50)
        tasks = {
            job.job_id: job.task_id
            for summary in threads.summaries()
            for job in job_views((await threads.state(summary.thread_id)).get("compute") or {})
        }
        return [
            JobView(
                job_id=status.job_id,
                task_id=tasks.get(status.job_id),
                state=status.state,
                stage=status.stage,
                run_ids=tuple(ref.run_id for ref in status.completed_runs),
                elapsed_seconds=status.elapsed_seconds,
                error=status.error,
            )
            for status in statuses
        ]

    @app.get("/api/docs/search", response_model=list[Passage])
    async def search(
        q: str,
        scope: Annotated[list[str] | None, Query()] = None,
        product: str | None = None,
        x_user: User = None,
        x_role: Role = None,
    ) -> Any:
        return await tool(
            caller(x_user, x_role),
            DOCS,
            "search_methodology",
            query=q,
            scope=scope or ["engine", "product"],
            product=product,
            k=8,
        )

    # The same endpoints for the Studio's pages, with the person kept by the server.
    app.mount(PREFIX, People(app, settings.principal))

    # The Studio's pages, with the screens of the agents alone ------------------------------

    if static is not None and (static / "index.html").is_file():
        index = static / "index.html"
        if (static / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

        def page() -> Response:
            text = index.read_text(encoding="utf-8")
            marked = text.replace("<html", '<html data-only="agents"', 1)
            return HTMLResponse(marked, headers={"Cache-Control": "no-store"})

        @app.get("/", include_in_schema=False)
        async def home() -> Response:
            return page()

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str) -> Response:
            if path.startswith("api/"):
                return JSONResponse({"message": "No such endpoint."}, status_code=404)
            target = (static / path).resolve()
            if target.is_file() and static.resolve() in target.parents:
                return FileResponse(target)
            return page()

    return app


async def wait_for(app: FastAPI, thread_id: str, timeout: float = 600.0) -> ThreadSummary:
    """Block until a thread's current step ends (tests and the command line)."""
    manager: ThreadManager = app.state.threads
    return await asyncio.wait_for(manager.wait(thread_id), timeout)
