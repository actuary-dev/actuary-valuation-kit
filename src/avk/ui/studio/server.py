"""The studio's HTTP server: a JSON API under /api and the built front end at /.

Start it with `avk-studio` (or `python -m avk.ui.studio`). It listens on 127.0.0.1 only: the studio
reads and writes local files and is meant for one person on their own machine. Other accounts on a
shared machine can reach that address too, so the API answers only a browser that opened the link
the studio printed (`avk.ui.studio.drafts`).
"""

import argparse
import itertools
import os
import shutil
import threading
import time
import webbrowser
from contextlib import suppress
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Any

import polars as pl
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from avk import api
from avk.ui.studio import (
    drafts,
    estimates,
    importer,
    movers,
    operations,
    packs,
    results,
    scopes,
    traces,
)
from avk.ui.studio.compose import (
    ComposeError,
    Setup,
    base_path,
    compose,
    full_paths,
    valuation_basis,
)
from avk.ui.studio.jobs import Job, JobManager, reason
from avk.ui.studio.store import RunMeta, Store, now, read_json, write_json

STATIC = Path(__file__).parent / "static"
EDITABLE_ROWS = 20_000


class LinkWorkspace(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = ""
    folder: str


class DemoBook(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product: str
    count: int = Field(200, gt=0, le=200_000)
    seed: int = 209
    features: bool = False
    name: str = ""


class CheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    setup: Setup


class RunRequest(BaseModel):
    """Either an approved scope with the digest the person saw (and their setup now, which must
    still be the approved one), or only a setup, composed and run in one step by a script."""

    model_config = ConfigDict(extra="forbid")
    setup: Setup | None = None
    scope: str | None = None
    digest: str | None = None


class AuditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policies: list[str] = Field(default_factory=list, max_length=50)
    first: int | None = Field(None, gt=0, le=50)
    product: str | None = None
    scenario: str | None = None
    basis: str | None = None
    case: str | None = None
    reference: str = "auto"
    verify: str = "offline"


class TableCache:
    """Recently read input tables by (file, name, modification time)."""

    def __init__(self, size: int = 24) -> None:
        self.size = size
        self.items: dict[tuple[str, str, float], pl.DataFrame] = {}
        self.lock = threading.Lock()

    def get(self, config: Path, name: str) -> pl.DataFrame:
        description = api.describe_run(config)
        info = next((item for item in description.inputs if item.name == name), None)
        if info is None:
            raise HTTPException(404, f"{config.name} has no input named {name}.")
        stamp = Path(info.path).stat().st_mtime if info.path and info.exists else 0.0
        key = (str(config), name, stamp)
        with self.lock:
            if key in self.items:
                return self.items[key]
        frame = api.read_input(config, name)
        with self.lock:
            self.items[key] = frame
            while len(self.items) > self.size:
                self.items.pop(next(iter(self.items)))
        return frame


def create_app(
    home: Path, *, access_key: str | None = None, idle: timedelta = drafts.IDLE
) -> FastAPI:
    """The studio over one home folder. With `access_key`, the API answers only a browser
    that has exchanged the key for a cookie; a test or an embedding application omits it."""
    store = Store(home)
    draft_store = drafts.DraftStore(store.home / "drafts", idle)
    draft_store.sweep()
    draft_store.sweep_in_background()
    jobs = JobManager(store.home / "jobs")
    frozen = scopes.ScopeStore(store, draft_store, jobs)
    cache = TableCache()
    catalogue: dict[str, Any] = {}
    described: tuple[api.ProductInfo, ...] | None = None  # what the catalogue was made from
    catalogue_lock = threading.Lock()
    app = FastAPI(title="AVK Valuation Studio", version=api.version())
    app.include_router(importer.router(store))
    app.include_router(packs.router(store))
    app.include_router(traces.router(store))

    @app.middleware("http")
    async def guard(request: Request, call_next: Any) -> Any:
        if drafts.allowed(request, store.home, access_key):
            return await call_next(request)
        return JSONResponse(
            {"detail": "Open the studio from the link it printed when it started."}, status_code=401
        )

    @app.exception_handler(api.AvkError)
    async def avk_error(_: Request, error: api.AvkError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=422)

    @app.exception_handler(ComposeError)
    async def compose_error(_: Request, error: ComposeError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=422)

    @app.exception_handler(drafts.SessionEnded)
    async def session_ended(_: Request, error: drafts.SessionEnded) -> JSONResponse:
        return JSONResponse({"detail": draft_store.ended_message()}, status_code=410)

    @app.exception_handler(scopes.ScopeRefused)
    async def scope_refused(_: Request, error: scopes.ScopeRefused) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.exception_handler(KeyError)
    async def missing(_: Request, error: KeyError) -> JSONResponse:
        return JSONResponse({"detail": str(error).strip("'\"")}, status_code=404)

    seriatim_measures: dict[str, dict[str, dict[str, Any]]] = {}

    def products() -> dict[str, Any]:
        """The products by code, described again when a package is enabled or disabled."""
        nonlocal described
        with catalogue_lock:
            infos = importer.catalog()
            if infos is not described:
                catalogue.clear()
                catalogue.update((info.code, asdict(info)) for info in infos)
                seriatim_measures.clear()
                described = infos
            return dict(catalogue)

    def seriatim_measure(product: str, column: str) -> dict[str, Any] | None:
        """The output dictionary row of one seriatim column, or None when unclassified."""
        with catalogue_lock:
            if product not in seriatim_measures:
                rows = api.output_dictionary([product]).filter(pl.col("Table") == "seriatim")
                seriatim_measures[product] = {
                    str(row["Output"]): row for row in rows.iter_rows(named=True)
                }
            return seriatim_measures[product].get(column)

    app.include_router(estimates.router(store, products))

    # Engine and catalogue ---------------------------------------------------------------

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "version": api.version(),
            "home": str(store.home),
            "demo_products": list(api.demo_products()),
            "time": now(),
        }

    @app.get("/api/catalog")
    def catalog() -> dict[str, Any]:
        return {"products": list(products().values())}

    # Workspaces -------------------------------------------------------------------------

    @app.get("/api/capabilities")
    def capabilities() -> dict[str, Any]:
        """What each product declares it supports, and the limits of every run of it. A null
        `supported` is left to the check."""
        rows = api.capabilities().rename(str.lower).to_dicts()
        # The product matrix omits Solvency II and negative answers for extra modes.
        declared = {(row["product"], row["run_mode"]) for row in rows}
        limits = {}
        for product in api.capability_manifest()["products"]:
            code = product["code"]
            limits[code] = product["restrictions"]
            for mode in ("SolvencyII", "USReserves", "USAnnuityReserves", "USGAAP"):
                if (code, mode) not in declared:
                    supported = product["modes"][mode]["supported"]
                    rows.append(dict(product=code, run_mode=mode, basis=None, supported=supported))
        return {"capabilities": rows, "limits": limits}

    @app.get("/api/workspaces")
    def workspaces() -> dict[str, Any]:
        return {"workspaces": [asdict(item) for item in store.workspaces()]}

    @app.post("/api/workspaces")
    def link(body: LinkWorkspace) -> dict[str, Any]:
        folder = Path(body.folder).expanduser()
        try:
            workspace = store.add_workspace(body.name or folder.name, folder)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return asdict(workspace)

    @app.delete("/api/workspaces/{workspace_id}")
    def unlink(workspace_id: str) -> dict[str, Any]:
        store.remove_workspace(workspace_id)
        return {"ok": True}

    @app.post("/api/workspaces/demo")
    def demo(body: DemoBook) -> dict[str, Any]:
        if body.product not in api.demo_products():
            raise HTTPException(422, f"There is no demo book for {body.product}.")
        name = body.name or f"Demo {body.product.replace('_', ' ').title()}"
        folder = store.book_folder(name)

        def finished(job: Job, result: dict[str, Any]) -> None:
            if result.get("ok"):
                store.add_workspace(name, folder, origin=f"demo:{body.product}")

        job = jobs.submit(
            "demo",
            {
                "folder": str(folder),
                "product": body.product,
                "count": body.count,
                "seed": body.seed,
                "features": body.features,
            },
            label=f"Generate {name} ({body.count} policies)",
            on_finish=finished,
        )
        return job.public()

    @app.get("/api/workspaces/{workspace_id}/runfiles")
    def runfiles(workspace_id: str) -> dict[str, Any]:
        workspace = store.workspace(workspace_id)
        return {"workspace": asdict(workspace), "run_files": store.run_files(workspace)}

    def config_path(workspace_id: str, file: str) -> Path:
        return base_path(store, Setup(workspace=workspace_id, run_file=file))

    @app.get("/api/workspaces/{workspace_id}/describe")
    def describe(workspace_id: str, file: str) -> dict[str, Any]:
        path = config_path(workspace_id, file)
        description = api.describe_run(path)
        return {
            "path": str(description.path),
            "settings": full_paths(description.settings, path),
            "raw": description.raw,
            "version": description.version,
            "declared": description.declared,
            # The files beside the run file come first.
            "setting_files": [
                item.relative_to(path.parent).as_posix()
                for level in ("*", "*/*")
                for item in sorted(path.parent.glob(level))
                if item.suffix.lower() in {".csv", ".xlsx", ".parquet", ".yaml", ".yml", ".json"}
                and item != path
                and item.parent.name != "output"
                and item.resolve().is_relative_to(path.parent)
                and item.is_file()
            ],
            "inputs": [asdict(item) for item in description.inputs],
            "scenarios": asdict(description.scenarios) if description.scenarios else None,
            "products": list(description.products),
        }

    @app.get("/api/workspaces/{workspace_id}/table")
    def table(
        workspace_id: str,
        file: str,
        name: str,
        offset: int = 0,
        limit: int = Query(EDITABLE_ROWS, le=EDITABLE_ROWS),
        q: str = "",
        sort: str | None = None,
        desc: bool = False,
        column: Annotated[list[str] | None, Query()] = None,
        value: Annotated[list[str] | None, Query()] = None,
    ) -> dict[str, Any]:
        frame = cache.get(config_path(workspace_id, file), name)
        data = results.page(
            frame,
            offset=offset,
            limit=limit,
            search=q,
            sort=sort,
            descending=desc,
            filters=list(zip(column or [], value or [], strict=False)),
        )
        data["editable"] = frame.height <= EDITABLE_ROWS
        data["identifier"] = api.identifier_column(frame.columns)
        return data

    @app.get("/api/workspaces/{workspace_id}/policy-ids")
    def policy_ids(
        workspace_id: str,
        file: str,
        name: str,
        q: str = "",
        column: Annotated[list[str] | None, Query()] = None,
        value: Annotated[list[str] | None, Query()] = None,
        sample: int | None = Query(None, gt=0),
    ) -> dict[str, Any]:
        """The identifiers of every row a search and filters keep, over the whole table.

        With `sample`, the first rows only; the answer says so and gives the full count."""
        frame = cache.get(config_path(workspace_id, file), name)
        identifier = api.identifier_column(frame.columns)
        if identifier is None:
            raise HTTPException(
                422,
                f"{name} has no column of policy numbers, so policies cannot be selected. Add "
                "one to "
                "the file.",
            )
        rows = results.matching(frame.lazy(), q, list(zip(column or [], value or [], strict=False)))
        found = rows.select(pl.col(identifier).cast(pl.String)).collect().to_series()
        ids = found if sample is None else found.head(sample)
        return {
            "identifier": identifier,
            "total": frame.height,
            "matched": found.len(),
            "ids": ids.to_list(),
            "sample": ids.len() < found.len(),
        }

    @app.get("/api/workspaces/{workspace_id}/policy-summary")
    def policy_summary(workspace_id: str, file: str, name: str) -> dict[str, Any]:
        """Counts and ranges of a model-point table, for the overview and filters."""
        frame = cache.get(config_path(workspace_id, file), name)
        columns = []
        for column in frame.columns:
            series = frame[column]
            entry: dict[str, Any] = {
                "name": column,
                "dtype": results.dtype_name(series.dtype),
                "nulls": series.null_count(),
            }
            if series.dtype.is_numeric():
                entry.update(
                    minimum=results._clean(series.min()),
                    maximum=results._clean(series.max()),
                    total=results._clean(float(series.sum())),
                )
            distinct = series.n_unique()
            entry["distinct"] = distinct
            if distinct <= 25:
                counts = series.cast(pl.String).value_counts(sort=True)
                entry["values"] = [[row[0], row[1]] for row in counts.iter_rows()]
            columns.append(entry)
        return {"rows": frame.height, "columns": columns}

    @app.get("/api/workspaces/{workspace_id}/file")
    def analysis_file(workspace_id: str, path: str) -> dict[str, Any]:
        """A CSV file a run file names directly (stress cases, correlations, case lists)."""
        workspace = store.workspace(workspace_id)
        target = Path(path)
        if not target.is_absolute():
            target = workspace.path() / target
        if target.suffix.lower() != ".csv" or not target.is_file():
            raise HTTPException(404, f"There is no CSV file at {path}. Check the path.")
        frame = pl.read_csv(target, infer_schema_length=None)
        return results.page(frame, limit=EDITABLE_ROWS) | {"path": str(target.resolve())}

    # Checks and runs --------------------------------------------------------------------

    @app.post("/api/check")
    def check(body: CheckRequest) -> dict[str, Any]:
        job_id_folder = store.home / "jobs" / f"check-{time.time_ns()}"
        folder = job_id_folder / "composed"
        folder.mkdir(parents=True)

        def finished(job: Job, result: dict[str, Any]) -> None:
            shutil.rmtree(folder, ignore_errors=True)  # it holds the edited and selected data

        try:
            compose(store, body.setup, folder)
        except Exception:
            shutil.rmtree(job_id_folder, ignore_errors=True)
            raise
        job = jobs.submit(
            "check",
            {"config": str(folder / "run.json")},
            label=f"Check {body.setup.run_file}",
            folder=job_id_folder / "job",
            on_finish=finished,
        )
        return job.public()

    def new_meta(run_id: str, settings: dict[str, Any], setup: dict[str, Any]) -> RunMeta:
        """The run's entry, from its run file's settings and the setup they came from."""
        products_run = list(settings.get("Products_to_run") or [])
        policies = setup.get("policies")
        run_type = str(settings.get("Run_Type"))
        named = f"{api.run_type_label(run_type)} {', '.join(map(api.product_label, products_run))}"
        # Two months of one book differ in their date only, so the name says it.
        with suppress(ValueError):
            day = date.fromisoformat(str(settings.get("Valuation_Date")))
            named += f", {day.day} {day:%b %Y}"
        return RunMeta(
            id=run_id,
            label=setup.get("label") or named,
            workspace=str(setup.get("workspace", "")),
            run_file=str(setup.get("run_file", "")),
            created=now(),
            run_type=run_type,
            products=products_run,
            valuation_date=str(settings.get("Valuation_Date")),
            changes=len(read_json(store.run_dir(run_id) / "changes.json", []) or []),
            policies=len(policies) if policies is not None else None,
        )

    def begin(meta: RunMeta) -> dict[str, Any]:
        """Queue the composed run folder of `meta`."""
        run_dir = store.run_dir(meta.id)

        def finished(job: Job, result: dict[str, Any]) -> None:
            fields: dict[str, Any] = {
                "status": job.status,
                "finished": job.finished,
                "seconds": job.seconds,
                "stage": job.status,
            }
            record = read_json(run_dir / "output" / "run_record.json", None) or {}
            if record.get("scope"):
                fields.update(
                    currency=record.get("currency"),
                    policy_months=scopes.workload(record["scope"])["policy_months"],
                )
            if result.get("ok"):
                fields.update(
                    files=result.get("files", []),
                    notes=result.get("notes", []),
                    kernels=result.get("kernels", {}),
                    digest=record.get("scope_digest") or meta.digest,
                    error="",
                )
            else:
                fields["error"] = reason(result)
            store.update_meta(meta.id, **fields)

        with jobs.lock:  # `finished` waits until the run's record names its job
            job = jobs.submit(
                "run",
                {"config": str(run_dir / "run.json")},
                label=meta.label,
                folder=run_dir / "job",
                run_id=meta.id,
                on_finish=finished,
            )
            meta.job = job.id
            store.save_meta(meta)
        return {"run": asdict(meta), "job": job.public()}

    @app.post("/api/runs")
    def start_run(request: Request, body: RunRequest) -> dict[str, Any]:
        if body.scope is None and body.setup is None:
            raise HTTPException(422, "Check and approve the run before you start it.")
        run_id, run_dir = store.new_run_dir()
        try:
            if body.scope is not None:
                token = drafts.session_token(request, store.home)
                seen, settings = frozen.take(
                    token, body.scope, body.digest or "", run_dir, body.setup
                )
                setup = read_json(run_dir / "setup.json", {})
                if body.setup is not None:
                    setup["label"] = body.setup.label
                meta = new_meta(run_id, settings, setup)
                meta.digest = seen["digest"]
                meta.approved = {key: seen["approval"][key] for key in ("by", "at")}
            else:
                assert body.setup is not None
                settings, _ = compose(store, body.setup, run_dir)
                meta = new_meta(run_id, settings, body.setup.model_dump())
            return begin(meta)
        except Exception:
            shutil.rmtree(run_dir, ignore_errors=True)
            raise

    @app.post("/api/runs/{run_id}/rerun")
    def rerun(run_id: str) -> dict[str, Any]:
        """The same scope again. The engine refuses it if anything in it has changed since."""
        source, before = store.run_dir(run_id), store.meta(run_id)
        record = read_json(source / "output" / "run_record.json", None) or {}
        digest = before.digest or record.get("scope_digest")
        if not digest:
            raise HTTPException(
                409,
                "This run did not record what it valued. Open its setup, then check and approve "
                "it as a new run.",
            )
        new_id, run_dir = store.new_run_dir()
        try:
            settings = scopes.copy_frozen(source, run_dir, digest)
            if not (run_dir / "scope.json").is_file():
                write_json(
                    run_dir / "scope.json",
                    {"digest": digest, "approval": None, "scope": record["scope"]},
                )
            meta = new_meta(new_id, settings, read_json(run_dir / "setup.json", {}) or {})
            meta.label, meta.digest = before.label, digest
            meta.approved, meta.rerun_of = before.approved, run_id
            return begin(meta)
        except Exception:
            shutil.rmtree(run_dir, ignore_errors=True)
            raise

    def live(meta: RunMeta) -> dict[str, Any]:
        data = asdict(meta)
        if meta.job and meta.job in jobs.jobs:
            job = jobs.get(meta.job)
            if job.status in ("queued", "running"):
                data.update(status=job.status, stage=job.stage, seconds=job.seconds)
        elif meta.status in ("queued", "running"):
            data["status"] = "interrupted"
        return data

    @app.get("/api/runs")
    def runs(workspace: str | None = None) -> dict[str, Any]:
        items = [
            live(meta) for meta in store.runs() if not workspace or meta.workspace == workspace
        ]
        return {"runs": items}

    @app.get("/api/runs/{run_id}")
    def run_detail(run_id: str) -> dict[str, Any]:
        meta = store.meta(run_id)
        run_dir = store.run_dir(run_id)
        output = run_dir / "output"
        state = live(meta)
        # Leave the output folder alone while the run writes it (see JobManager._stage).
        busy = state["status"] in ("queued", "running")
        files = [] if busy else results.list_outputs(output, products())
        record = None if busy else read_json(output / "run_record.json", None)
        approved = read_json(run_dir / "scope.json", None)
        actual = (record or {}).get("scope")
        return {
            "run": state,
            # What changed between the approved scope and the one a refused run found.
            "drift": list(api.scope_differences(approved["scope"], actual))
            if approved and actual
            else [],
            "changes": read_json(run_dir / "changes.json", []),
            "setup": read_json(run_dir / "setup.json", {}),
            "run_file": read_json(run_dir / "run.json", {}),
            "record": record,
            "files": files,
            "headline": results.headline(output, files, products(), record),
            "audits": audits(run_dir),
        }

    @app.post("/api/runs/{run_id}/stop")
    def stop(run_id: str) -> dict[str, Any]:
        meta = store.meta(run_id)
        if meta.job and meta.job in jobs.jobs:
            jobs.stop(meta.job)
        with jobs.lock:  # a run that ended by itself in the meantime keeps its result
            meta = store.meta(run_id)
            if meta.status in ("queued", "running"):
                meta = store.update_meta(run_id, status="stopped", stage="stopped")
        return live(meta)

    @app.patch("/api/runs/{run_id}")
    def rename(run_id: str, body: dict[str, str]) -> dict[str, Any]:
        label = str(body.get("label", "")).strip()
        if not label:
            raise HTTPException(422, "Give the run a name.")
        return live(store.update_meta(run_id, label=label))

    @app.delete("/api/runs/{run_id}")
    def delete_run(run_id: str) -> dict[str, Any]:
        meta = store.meta(run_id)
        if meta.job in jobs.jobs and jobs.get(meta.job).status in ("queued", "running"):
            raise HTTPException(409, "Stop the run before you delete it.")
        shutil.rmtree(store.run_dir(run_id))
        return {"ok": True}

    @app.get("/api/runs/{run_id}/output")
    def output_table(
        run_id: str,
        path: str,
        offset: int = 0,
        limit: int = Query(500, le=20_000),
        q: str = "",
        sort: str | None = None,
        desc: bool = False,
        columns: Annotated[list[str] | None, Query()] = None,
        column: Annotated[list[str] | None, Query()] = None,
        value: Annotated[list[str] | None, Query()] = None,
    ) -> dict[str, Any]:
        target = _output_file(store, run_id, path)
        if target.suffix not in (".csv", ".parquet"):
            text = target.read_text(encoding="utf-8", errors="replace")
            return {"text": text[-200_000:]}
        record = read_json(store.run_dir(run_id) / "output" / "run_record.json", None) or {}
        return results.read_output(
            target,
            currencies=(record.get("scope") or {}).get("currencies") or {},
            offset=offset,
            limit=limit,
            search=q,
            sort=sort and api.column_name(sort),
            descending=desc,
            columns=[api.column_name(name) for name in columns or ()] or None,
            filters=list(zip(map(api.column_name, column or []), value or [], strict=False)),
        )

    @app.get("/api/runs/{run_id}/series")
    def series(
        run_id: str,
        path: str,
        columns: Annotated[list[str] | None, Query()] = None,
        scenario: str | None = None,
    ) -> dict[str, Any]:
        target = _output_file(store, run_id, path)
        try:
            return results.column_values(
                target, [api.column_name(name) for name in columns or ()], scenario=scenario
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    def run_record(run_id: str) -> dict[str, Any]:
        return read_json(store.run_dir(run_id) / "output" / "run_record.json", None) or {}

    @app.get("/api/runs/{run_id}/movers")
    def policy_movers(
        run_id: str,
        other: str,
        path: str,
        column: str,
        scenario: str | None = None,
        pair: str | None = None,
        other_path: str | None = None,
        headline: bool = False,
    ) -> dict[str, Any]:
        """Changes by policy. `pair` is the digest the comparison was opened with. With
        `other_path`, the output of one case is compared with that of another. `headline` asks
        for the values at the step of the headline figures, where they can be calculated."""
        column = api.column_name(column)
        seen = run_pair(run_id, other)
        if pair is not None and pair != seen["digest"]:
            raise HTTPException(409, "One of these runs has changed. Choose the two runs again.")
        if seen["blocked"]:
            raise HTTPException(
                409,
                "These runs are in different currencies, so their amounts are not subtracted. "
                "Choose "
                "two runs in one currency.",
            )
        a = _output_file(store, run_id, path)
        b = _output_file(store, other, other_path or path)
        info = results.classify(a.name, products())
        second = results.classify(b.name, products())
        same = (second["kind"], second["product"]) == ("seriatim", info["product"])
        if other_path is None:
            same = same and a.name == b.name
        if not same or a.suffix not in (".csv", ".parquet") or a.suffix != b.suffix:
            raise HTTPException(
                422,
                "Only one of the runs has this table of policies. Choose a table that both have.",
            )
        product = products()[info["product"]]
        measure = seriatim_measure(info["product"], column)
        held = [
            api.currency_of(run_record(key), info["product"], found["case"] or "Base")
            for key, found in ((run_id, info), (other, second))
        ]
        currency = api.pair_currency(held[0], held[1], ("A", "B"))
        try:
            additive = measure is not None and bool(measure["Summable"])
            step = product["seriatim_steps"].get(column)
            if headline and step not in (None, product["headline_step"]):
                try:
                    a, b = (
                        movers.by_policy(
                            store.run_dir(key),
                            info["product"],
                            None if found["case"] in (None, "Base") else found["case"],
                            column,
                            product["headline_step"],
                        )
                        for key, found in ((run_id, info), (other, second))
                    )
                    step = product["headline_step"]
                except ValueError:
                    pass  # the opening values are shown, and the screen says so
            return movers.compare(a, b, column, scenario, additive=additive) | {
                "step": step,
                "headline_step": product["headline_step"],
                "measure": None
                if measure is None
                else {
                    key.lower(): measure[key] for key in ("Kind", "Sign", "Aggregation", "Evidence")
                }
                | {"units": api.in_currency(measure["Units"], currency)},
            }
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except pl.exceptions.PolarsError as error:
            raise HTTPException(
                422, "The policy tables of these runs cannot be read. Run them again."
            ) from error

    @app.get("/api/runs/{run_id}/pair")
    def run_pair(run_id: str, other: str) -> dict[str, Any]:
        """Whether two completed runs agree on what they measure, aspect by aspect."""
        metas = [store.meta(key) for key in (run_id, other)]
        if any(meta.status != "completed" for meta in metas):
            raise HTTPException(
                409, "One of these runs is not completed. Choose two completed runs."
            )
        records = [run_record(key) for key in (run_id, other)]
        products = sorted(set(metas[0].products) | set(metas[1].products))
        checks = [check.as_dict() for check in api.pair_checks(records[0], records[1], products)]
        return {
            "checks": checks,
            "review": sum(1 for check in checks if check["effect"] == "review"),
            "blocked": any(check["effect"] == "block" for check in checks),
            "digest": api.pair_digest(records[0], records[1]),
        }

    @app.get("/api/runs/{run_id}/download")
    def download(run_id: str, path: str) -> FileResponse:
        run_dir = store.run_dir(run_id)
        try:
            target = results.safe_file(run_dir, path)
        except FileNotFoundError as error:
            raise HTTPException(
                404, f"This run has no file {path}. Choose another under Tables."
            ) from error
        return FileResponse(target, filename=target.name)

    @app.get("/api/runs/{run_id}/workbook")
    def workbook(run_id: str) -> Response:
        """The figures and tables of a run as one Excel workbook."""
        detail = run_detail(run_id)
        if detail["run"]["status"] != "completed":
            raise HTTPException(
                409, "This run is not completed, so it has no results to export. Press Rerun first."
            )
        book = results.workbook(
            store.run_dir(run_id) / "output", detail["run"], detail["files"], detail["headline"]
        )
        return Response(
            book, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

    @app.get("/api/runs/{run_id}/log")
    def run_log(run_id: str) -> dict[str, Any]:
        run_dir = store.run_dir(run_id)
        parts = []
        for name in ("output/main.log", "output/error.log", "job/log.txt"):
            path = run_dir / name
            if path.is_file():
                text = path.read_text(encoding="utf-8", errors="replace").strip()
                if text:
                    parts.append({"name": name, "text": text[-50_000:]})
        result = read_json(run_dir / "job" / "result.json", None)
        return {"logs": parts, "result": result}

    # Audit workbooks --------------------------------------------------------------------

    def audits(run_dir: Path) -> list[dict[str, Any]]:
        found = []
        for path in sorted((run_dir / "audit").glob("*/audit.json"), reverse=True):
            data = read_json(path, {}) or {}
            job_id = data.get("job", "")
            if job_id in jobs.jobs:
                job = jobs.get(job_id)
                data["status"], data["stage"] = job.status, job.stage
                data["seconds"] = job.seconds
                if job.status in ("failed", "stopped"):
                    data["error"] = reason({"error": job.error, "message": job.message})
            elif data.get("status") in ("queued", "running"):
                data["status"] = "interrupted"
            found.append(data)
        return found

    @app.post("/api/runs/{run_id}/audit")
    def audit(run_id: str, body: AuditRequest) -> dict[str, Any]:
        meta = store.meta(run_id)
        run_dir = store.run_dir(run_id)
        if meta.status != "completed":
            raise HTTPException(
                409,
                "This run is not completed, so it has no audit workbook. Choose a completed run.",
            )
        if body.reference not in ("auto", "all", "outputs", "none"):
            raise HTTPException(422, "reference must be auto, all, outputs or none")
        if body.verify not in ("none", "offline", "excel"):
            raise HTTPException(422, "verify must be none, offline or excel")
        if not body.policies and body.first is None:
            raise HTTPException(
                422, "No policy is chosen. Choose 1 to 50 policies for the workbook."
            )
        product = body.product or (meta.products[0] if len(meta.products) == 1 else None)
        if product is None:
            raise HTTPException(422, "This run has several products. Choose one.")
        moment = stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        for number in itertools.count(2):
            folder = run_dir / "audit" / stamp
            try:
                folder.mkdir(parents=True)
                break
            except FileExistsError:  # another workbook asked for in the same second
                stamp = f"{moment}-{number}"
        config = run_dir / "run.json"
        run_output: str | None = str(run_dir / "output")
        note = "Reconciled with this run's seriatim results"
        if meta.run_type not in ("Valuation", "Sensitivities"):
            basis = valuation_basis(config, folder / "unused-output")
            config = folder / "valuation-basis.json"
            write_json(config, basis)
            run_output = None
            note = (
                f"The projection of this {meta.run_type} run's inputs on the valuation basis; "
                "its run-type aggregation is outside the workbook"
            )
        record_of_run = read_json(run_dir / "output" / "run_record.json", None) or {}
        name = f"{product}_audit_{stamp}.xlsx"
        args = {
            "config": str(config),
            "policies": body.policies,
            "first": body.first,
            "product": product,
            "scenario": body.scenario,
            "basis": body.basis,
            "case": body.case,
            "reference": body.reference,
            "verify": body.verify,
            "output": str(folder / name),
            "run_output": run_output,
            "inputs": {
                item["path"]: item.get("sha256")
                for item in (record_of_run.get("inputs") or {}).values()
            },
        }
        record: dict[str, Any] = {
            "id": stamp,
            "file": f"audit/{stamp}/{name}",
            "created": now(),
            "request": body.model_dump(),
            "product": product,
            "note": note,
            "status": "queued",
        }

        def finished(job: Job, result: dict[str, Any]) -> None:
            record.update(
                status=job.status,
                seconds=job.seconds,
                result=result if result.get("ok") else None,
                error="" if result.get("ok") else reason(result),
            )
            write_json(folder / "audit.json", record)

        with jobs.lock:  # `finished` waits until the audit record names its job
            job = jobs.submit(
                "replicate",
                args,
                label=f"Audit workbook for {meta.label}",
                folder=folder / "job",
                run_id=run_id,
                on_finish=finished,
            )
            record["job"] = job.id
            write_json(folder / "audit.json", record)
        return record | {"job": job.public()}

    # Jobs -------------------------------------------------------------------------------

    @app.get("/api/jobs")
    def all_jobs() -> dict[str, Any]:
        return {"jobs": [job.public() for job in jobs.all()][-50:]}

    @app.get("/api/jobs/{job_id}")
    def job_detail(job_id: str) -> dict[str, Any]:
        job = jobs.get(job_id)
        data = job.public()
        if job.status in ("completed", "failed"):
            data["result"] = read_json(Path(job.folder) / "result.json", None)
        data["log"] = jobs.log(job_id, 40)
        return data

    @app.post("/api/jobs/{job_id}/stop")
    def stop_job(job_id: str) -> dict[str, Any]:
        return jobs.stop(job_id).public()

    app.include_router(operations.router())
    app.include_router(drafts.router(draft_store, store.home, access_key))
    app.include_router(scopes.router(frozen))

    # Front end --------------------------------------------------------------------------

    if (STATIC / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")

        @app.get("/{rest:path}", include_in_schema=False)
        def spa(rest: str) -> Response:
            if rest.startswith("api/"):
                raise HTTPException(404, "Not found")
            candidate = (STATIC / rest).resolve()
            if rest and STATIC.resolve() in candidate.parents and candidate.is_file():
                return FileResponse(candidate)
            # Asset names change with every build: never reuse a cached page that names old ones.
            return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def _output_file(store: Store, run_id: str, path: str) -> Path:
    try:
        return results.safe_file(store.run_dir(run_id) / "output", path)
    except FileNotFoundError as error:
        raise HTTPException(
            404, f"This run has no table {path}. Choose another under Tables."
        ) from error


def main(argv: list[str] | None = None) -> int:
    import uvicorn

    parser = argparse.ArgumentParser(prog="avk-studio", description="AVK Valuation Studio")
    parser.add_argument(
        "--home",
        type=Path,
        default=Path.home() / "avk-studio",
        help="folder for workspaces, runs and audit workbooks (default ~/avk-studio)",
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    parser.add_argument(
        "--idle-minutes",
        type=int,
        default=round(drafts.IDLE.total_seconds() / 60),
        help="delete unsaved changes after this long without use (default 480)",
    )
    args = parser.parse_args(argv)
    if args.idle_minutes < 1:
        parser.error("--idle-minutes must be at least 1")
    key = drafts.access_key(args.home)
    app = create_app(args.home, access_key=key, idle=timedelta(minutes=args.idle_minutes))
    # The key follows "#", which a browser never sends to a server or writes to its log.
    url = f"http://127.0.0.1:{args.port}/#key={key}"
    shown = url.partition("#")[0] if os.environ.get("AVK_HIDE_KEY") else url
    print(
        f"AVK Valuation Studio {api.version()} at {shown} (home {args.home.resolve()})", flush=True
    )
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    return 0
