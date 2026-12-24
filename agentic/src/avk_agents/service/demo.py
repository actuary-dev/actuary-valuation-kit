"""`avk-agents demo init`: build the demo workspace the walkthroughs run on (plan 9, 11, 14).

Everything here is invented: the books come from `avk.api.generate_demo` and the saved tables
from the engine's own demo (`tests/saved/demo`). The steps, each idempotent, are:

1. `warm`: compile (or load) each product's Valuation kernel under the engine lock (G-10), so
   the engine worker does not refuse a cold kernel in business hours.
2. `templates`: the opening and closing templates of each demo book
   (`catalog.templates.bootstrap_demo_templates`; one template lineage per book).
3. `valuations`: the official opening and closing Valuation runs, submitted through the
   valuation-engine service, approved by the demo reviewer and executed by its worker, one run
   at a time under the engine lock. They are ingested with their template and lineage.
4. `capital_ifrs`: for UNIT_LINKED, StressCapital runs at both dates and the closing IFRS 17
   roll-forward, built from the same template inputs (the closing basis for the closing runs,
   the opening basis as the roll-forward's prior assumptions), run under the engine lock and
   ingested with the closing template and the book's lineage, so A8 sees one lineage across
   run types.
5. `saved`: the saved demo tables (`tests/saved/demo/10000/<product>/*`) as saved references.
6. `assumptions`: the opening and closing assumption sets registered and approved
   (`demo-ul-be@1` and `@2`; invented sign-offs).
7. `docs`: the methodology-docs index of the repository's current commit.
8. `governance`: the invented governance records (`agentic/demo/governance`).

A manifest of what was built, with the seconds each step took, is written to
`<home>/demo-workspace.json`. Re-running finds every piece in place and changes nothing.
"""

from __future__ import annotations

import json
import shutil
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

from avk_agents.catalog.assumption_registry import AssumptionRegistry
from avk_agents.catalog.duckdb_catalog import Catalog
from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.ingest import ingest_run, ingest_saved
from avk_agents.catalog.run_store import RunStore
from avk_agents.catalog.templates import (
    bootstrap_demo_templates,
    template_lineage,
)
from avk_agents.config import Settings
from avk_agents.jobs import warmup
from avk_agents.jobs.lock import engine_lock
from avk_agents.jobs.worker import EngineWorker
from avk_agents.mcp_servers.methodology_docs.indexer import build_index
from avk_agents.mcp_servers.valuation_engine.service import ValuationEngineService
from avk_agents.schemas.engine import JobTicket, RunSpec
from avk_agents.schemas.plan import ApprovalRecord
from avk_agents.schemas.provenance import RunRef
from avk_agents.schemas.tools import Principal, TemplateRef, ToolError

DEMO_PRODUCTS: tuple[str, ...] = ("UNIT_LINKED", "TERM")
DEMO_POLICIES = 500  # at most 1,000 (work-package rule 5); the plan's 10k is illustrative
DEMO_SEED = 209
CAPITAL_PRODUCTS = ("UNIT_LINKED",)
SAVED_COUNT = 10000
DEMO_REVIEWER = Principal(user_id="demo-reviewer", role="reviewer")
MANIFEST = "demo-workspace.json"

Echo = Callable[[str], None]


class DemoError(RuntimeError):
    """A demo step could not complete (the message says which and why)."""


def _quiet(message: str) -> None:
    del message


@contextmanager
def _step(report: dict[str, Any], name: str, echo: Echo) -> Iterator[dict[str, Any]]:
    echo(f"demo init: {name} ...")
    started = time.perf_counter()
    detail: dict[str, Any] = {}
    yield detail
    seconds = round(time.perf_counter() - started, 1)
    report["steps"].append({"step": name, "seconds": seconds, **detail})
    echo(f"demo init: {name} done in {seconds} s")


def _ticket(result: JobTicket | ToolError | ApprovalRecord) -> JobTicket:
    if isinstance(result, ToolError):
        raise DemoError(f"{result.tool}: {result.code}: {result.message}")
    assert isinstance(result, JobTicket)
    return result


def submit_official(service: ValuationEngineService, spec: RunSpec, purpose: str) -> JobTicket:
    """Designate the demo valuation, including a valuation already stored."""
    ticket = _ticket(service.submit_run(spec, purpose))
    standings = service.get_run_standing(list(ticket.run_ids))
    if ticket.state == "completed" and all(
        run_id in standings and standings[run_id].standing == "official"
        for run_id in ticket.run_ids
    ):
        return ticket
    approval = service.issue_approval(
        ticket.spec_sha256 or "",
        "approve",
        "official demo valuation (demo init)",
        designate_official=True,
    )
    if isinstance(approval, ToolError):
        raise DemoError(f"approval refused: {approval.code}: {approval.message}")
    if ticket.state == "awaiting_approval":
        ticket = _ticket(service.submit_run(spec, purpose, approval.approval_token))
    return ticket


def _book_folder(settings: Settings, product: str, policies: int, seed: int) -> Path:
    return settings.home / "demo-books" / f"{product}-{policies}-{seed}"


def _derived_run_files(book: Path, runs_root: Path) -> dict[str, Path]:
    """StressCapital (opening, closing) and the IFRS 17 roll-forward from the book's files.

    The capital runs reuse the opening and closing template run files exactly, with the run
    type and the book's stress set added. The roll-forward takes the closing template's inputs
    as its current assumptions and the opening template's interest and lapse tables as its
    prior assumptions (`Roll_Forward.Opening.Tables`), so the CSM shows an assumptions step.
    """
    derived = book / "derived"
    derived.mkdir(exist_ok=True)
    stress_set = (book / "stress-source.yaml").resolve()
    files: dict[str, Path] = {}
    for kind in ("opening", "closing"):
        content = json.loads((book / f"{kind}.json").read_bytes())
        content["Run_Type"] = "StressCapital"
        content["Stress_Set"] = str(stress_set)
        content["Output_path"] = str(runs_root / f"capital-{kind}")
        target = derived / f"capital-{kind}.json"
        _write_json(target, content)
        files[f"capital_{kind}"] = target
    opening = json.loads((book / "opening.json").read_bytes())
    closing = json.loads((book / "closing.json").read_bytes())
    rollforward = json.loads((book / "rollforward.json").read_bytes())
    replace = rollforward["Inputs"]["Replace"]
    closing_replace = closing["Inputs"]["Replace"]
    changed = sorted(
        name
        for name, location in closing_replace.items()
        if name in replace
        and opening["Inputs"]["Replace"].get(name) != location
        and name not in rollforward["IFRS17"]["Roll_Forward"]["Opening"]["Policy_Data"]
    )
    for name in changed:
        replace[name] = closing_replace[name]
    opening_spec = rollforward["IFRS17"]["Roll_Forward"]["Opening"]
    if changed:
        opening_spec["Tables"] = {name: opening["Inputs"]["Replace"][name] for name in changed}
    for name, value in list(replace.items()):
        if isinstance(value, dict) and not Path(value["Path"]).is_absolute():
            replace[name] = {**value, "Path": str((book / value["Path"]).resolve())}
    rollforward["Output_path"] = str(runs_root / "ifrs17-rollforward")
    target = derived / "ifrs17-rollforward.json"
    _write_json(target, rollforward)
    files["ifrs_rollforward"] = target
    return files


def _write_json(path: Path, content: Mapping[str, Any]) -> None:
    text = json.dumps(content, indent=2, sort_keys=True) + "\n"
    if not path.is_file() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")


def _completed(output: Path) -> bool:
    record = output / "run_record.json"
    return record.is_file() and json.loads(record.read_bytes()).get("status") == "completed"


def run_and_ingest(
    settings: Settings,
    store: RunStore,
    catalog: Catalog,
    engine: EngineBuild,
    run_file: Path,
    *,
    purpose: str,
    template_id: str,
    lineage: str,
) -> RunRef:
    """Run one derived run file under the engine lock (unless already done), then ingest it."""
    from avk.api import run as engine_run

    content = json.loads(run_file.read_bytes())
    output = Path(content["Output_path"])
    if not _completed(output):
        shutil.rmtree(output, ignore_errors=True)
        with engine_lock(settings.engine_lock):
            engine_run(run_file)
    if not _completed(output):
        raise DemoError(f"the engine run of {run_file.name} did not complete")
    return ingest_run(
        store,
        output,
        engine,
        purpose=purpose,
        config=run_file,
        catalog=catalog,
        template_id=template_id,
        template_lineage=lineage,
    )


def init_demo(
    settings: Settings,
    *,
    policies: int = DEMO_POLICIES,
    seed: int = DEMO_SEED,
    products: Sequence[str] = DEMO_PRODUCTS,
    saved: bool = True,
    docs: bool = True,
    echo: Echo = _quiet,
) -> dict[str, Any]:
    """Build (or confirm) the demo workspace; return the manifest written to the home."""
    if not 1 <= policies <= 1000:
        raise DemoError("demo books have between 1 and 1,000 policies")
    settings = settings.ensure()
    started = time.perf_counter()
    report: dict[str, Any] = {
        "policies": policies,
        "seed": seed,
        "products": list(products),
        "steps": [],
        "templates": {},
        "runs": {},
    }
    service = ValuationEngineService(settings, DEMO_REVIEWER)

    with _step(report, "warm", echo) as detail:
        warm = {}
        cold = []
        for product in products:
            identity = warmup.valuation_identity(product)
            if identity and warmup.is_warm(settings, product, identity):
                warm[product] = identity
            else:
                cold.append(product)
        if cold:
            warm.update(warmup.warm_products(settings, cold))
        detail["kernels"] = {code: identity[:16] for code, identity in warm.items()}

    with _step(report, "templates", echo) as detail:
        with engine_lock(settings.engine_lock):  # the generator may project opening balances
            templates = bootstrap_demo_templates(
                settings, policies=policies, seed=seed, products=products
            )
        report["templates"] = {
            product: {kind: ref.template_id for kind, ref in refs.items()}
            for product, refs in templates.items()
        }
        detail["count"] = sum(len(refs) for refs in templates.values())

    with _step(report, "valuations", echo) as detail:
        worker = EngineWorker(
            settings,
            queue=service.queue,
            store=service.store,
            catalog=service.catalog,
            engine=service.engine,
            limits=service.limits,
            specs=service.spec_store,
            artefacts=service.artefacts,
        )
        executed = 0
        for product, refs in templates.items():
            for kind, ref in refs.items():
                # One job at a time: G-9 caps the active jobs of one user.
                spec = RunSpec(template_id=ref.template_id, run_type="Valuation", product=product)
                ticket = submit_official(
                    service, spec, f"Official {kind} valuation of the {product} demo book"
                )
                if ticket.state != "completed":
                    executed += worker.run_pending()
                job = service.get_job(ticket.job_id)
                if isinstance(job, ToolError) or job.state != "completed":
                    state = job.message if isinstance(job, ToolError) else job.state
                    raise DemoError(
                        f"official valuation {product}:{kind} did not complete: {state}"
                    )
                report["runs"][f"{product}:{kind}_valuation"] = ticket.run_ids[0]
        detail["executed"] = executed

    with _step(report, "capital_ifrs", echo) as detail:
        engine = service.engine
        for product in (p for p in products if p in CAPITAL_PRODUCTS):
            refs = templates[product]
            book = _book_folder(settings, product, policies, seed)
            lineage = template_lineage(product, policies, seed)
            runs_root = settings.home / "demo-runs" / book.name
            files = _derived_run_files(book, runs_root)
            plan: tuple[tuple[str, str, TemplateRef], ...] = (
                ("capital_opening", "Official opening capital of the demo book", refs["opening"]),
                ("capital_closing", "Official closing capital of the demo book", refs["closing"]),
                (
                    "ifrs_rollforward",
                    "Official IFRS 17 roll-forward of the demo book",
                    refs["closing"],
                ),
            )
            for role, purpose, template in plan:
                made = run_and_ingest(
                    settings,
                    service.store,
                    service.catalog,
                    engine,
                    files[role],
                    purpose=f"{purpose} ({product})",
                    template_id=template.template_id,
                    lineage=lineage,
                )
                report["runs"][f"{product}:{role}"] = made.run_id
        detail["runs"] = sum(1 for key in report["runs"] if ":capital" in key or ":ifrs" in key)

    if saved:
        with _step(report, "saved", echo) as detail:
            root = settings.repo_root / "tests" / "saved" / "demo" / str(SAVED_COUNT)
            manifest = root.parent / "MANIFEST.json"
            refs_saved = [
                ingest_saved(
                    service.store, folder, manifest, settings.repo_root, catalog=service.catalog
                )
                for product in products
                if (root / product).is_dir()
                for folder in sorted(p for p in (root / product).iterdir() if p.is_dir())
            ]
            report["saved"] = [ref.run_id for ref in refs_saved]
            detail["count"] = len(refs_saved)

    with _step(report, "assumptions", echo) as detail:
        registry = AssumptionRegistry(settings.approval_register)
        sets: list[str] = []
        for product in (p for p in products if p == "UNIT_LINKED"):
            book = _book_folder(settings, product, policies, seed)
            for kind, effective in (("opening", date(2025, 1, 1)), ("closing", date(2025, 7, 1))):
                ref_set = registry.register_from_run_file(book / f"{kind}.json", "demo-ul-be")
                if ref_set.approval != "approved":
                    registry.approve_assumption_set(
                        book / f"{kind}.json",
                        "demo-ul-be",
                        by=DEMO_REVIEWER.user_id,
                        products=(product,),
                        bases=("be",),
                        effective_from=effective,
                    )
                sets.append(ref_set.assumption_set_id)
        report["assumption_sets"] = sets
        detail["count"] = len(sets)

    if docs:
        with _step(report, "docs", echo) as detail:
            detail["commit"] = report["docs_commit"] = build_index(settings)

    with _step(report, "governance", echo) as detail:
        source = Path(__file__).resolve().parents[3] / "demo" / "governance"
        target = settings.governance
        target.mkdir(parents=True, exist_ok=True)
        copied = 0
        for path in sorted(_records(source)):
            destination = target / path.name
            if not destination.is_file() or destination.read_bytes() != path.read_bytes():
                shutil.copyfile(path, destination)
                copied += 1
        detail["records"] = len(list(_records(target)))
        detail["copied"] = copied

    report["seconds"] = round(time.perf_counter() - started, 1)
    (settings.home / MANIFEST).write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return report


def _records(folder: Path) -> Iterable[Path]:
    if not folder.is_dir():
        return ()
    return (p for p in folder.iterdir() if p.suffix in (".yaml", ".yml", ".json"))


def manifest(settings: Settings) -> dict[str, Any] | None:
    """The demo manifest of a home folder, or None before `demo init`."""
    path = settings.home / MANIFEST
    if not path.is_file():
        return None
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data
