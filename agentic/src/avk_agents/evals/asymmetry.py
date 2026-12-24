"""Asymmetry books on the engine (plan section 14, dataset 3; mechanisms of plan 9.3).

Each book is the invented unit-linked demo book (`avk.api.generate_demo`, fixed seed) with the
levers that shape a down/up interest-shock asymmetry set one at a time: the maturity guarantee
(the `ul_variants` guarantee fields) and dynamic lapse (the `Dynamic_Lapse` run setting). The
book lives in a workspace of its own, `<home>/asymmetry-books/<name>`, so that the scope finds
only its official valuation (and, for one book, its official StressCapital run). For every lever
that is on, a counterfactual variant of the official template with that lever off is registered,
as a reviewer would register it (plan 9.3, row 8; `TemplateRef.switches_off`).

UL opening balances are not reproducible bit for bit on regeneration (gap G12), so a book is
generated once and stored; every build checks the stored book against the digests the dataset
records (`BookDigests`), and refuses a book that does not match them.

The evaluation asks the Q3 question on each book through the service, as `driver.Session` asks
any example: the ladder and the counterfactual ladders run through the engine worker, one run at
a time under the engine lock. The mechanisms the released answer names are read from its
findings (topic `floor` is N1, `n2` N2, `n3` N3, `n4` N4; a ruled-out finding names nothing) and
scored against the book's labels: recall over the mechanisms it must name, precision over the
labelled mechanisms it names.
"""

from __future__ import annotations

import copy
import csv
import dataclasses
import io
import json
import shutil
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from avk.api import catalog as product_catalog
from avk.api import generate_demo

from avk_agents.agents.offline.synthesiser import ruled_out, topics
from avk_agents.agents.state import current_findings
from avk_agents.catalog.templates import TemplateRecord, TemplateRegistry, template_lineage
from avk_agents.config import Settings
from avk_agents.jobs import warmup
from avk_agents.jobs.lock import engine_lock
from avk_agents.jobs.worker import EngineWorker
from avk_agents.mcp_servers.valuation_engine.service import ValuationEngineService
from avk_agents.schemas.engine import RunSpec
from avk_agents.schemas.plan import Draft
from avk_agents.schemas.tools import ToolError
from avk_agents.service.cli import ensure_docs_index
from avk_agents.service.demo import DEMO_REVIEWER, DemoError, run_and_ingest, submit_official

from .datasets import AsymmetryBook, AsymmetryBooks, BookDigests, Example, Expect
from .driver import ExampleRun, Session, requester_settings
from .evaluators import Score

Echo = Callable[[str], None]

GUARANTEE_FIELDS = ("gmmb_on", "gmmb_premium_multiple", "guarantee_charge")
# Off: no maturity guarantee and no charge for it. On: the demo's ULIP_MATURITY_GUARANTEE terms
# (a top-up to 100% of premiums paid, for a 0.4% annual charge).
GUARANTEE = {
    "off": {"gmmb_on": 0.0, "gmmb_premium_multiple": 0.0, "guarantee_charge": 0.0},
    "all": {"gmmb_on": 1.0, "gmmb_premium_multiple": 1.0, "guarantee_charge": 0.004},
}
# The engine's documented example parameters (docs/unit-linked-stochastic.md): slope 2 on
# moneyness, the multiplier bounded to [0.5, 1.5].
_OFF = {"Enabled": False, "Slope": 2.0, "Floor": 0.5, "Cap": 1.5}
_ON = {**_OFF, "Enabled": True}
DYNAMIC_LAPSE: dict[str, dict[str, dict[str, Any]]] = {
    "mc": {"reserving": _OFF, "be": _OFF, "mc": _ON},
    "reserving": {"reserving": _ON, "be": _ON, "mc": _OFF},
}
# Finding topics (agents.specialists) -> plan 9.3 mechanism ids.
TOPICS = {"floor": "N1", "n2": "N2", "n3": "N3", "n4": "N4"}
MARKER = ".complete"


class BookError(DemoError):
    """A stored asymmetry book that is missing its digests or no longer matches them."""


def guarantee_table(source: bytes, fields: Mapping[str, float]) -> bytes:
    """The `ul_variants` table with the guarantee fields set on every variant except a pension
    variant, which the engine requires to keep its own guarantee (docs/products/unit-linked)."""
    rows = list(csv.reader(io.StringIO(source.decode("utf-8-sig"), newline="")))
    header = rows[0]
    key, name, value = header.index("key"), header.index("field"), header.index("value")
    pensions = {
        row[key] for row in rows[1:] if row and row[name] == "pension_on" and float(row[value])
    }
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    for row in rows[1:]:
        if not row:
            continue
        if row[name] in fields and row[key] not in pensions:
            row[value] = repr(float(fields[row[name]]))
        writer.writerow(row)
    return out.getvalue().encode("utf-8")


def _write_json(path: Path, content: Mapping[str, Any]) -> Path:
    text = json.dumps(content, indent=2, sort_keys=True) + "\n"
    if not path.is_file() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _absolute(content: dict[str, Any], folder: Path) -> None:
    for name, value in list(content["Inputs"]["Replace"].items()):
        location = dict(value) if isinstance(value, dict) else {"Path": value}
        path = Path(location["Path"])
        location["Path"] = str(path if path.is_absolute() else (folder / path).resolve())
        content["Inputs"]["Replace"][name] = location


def run_files(folder: Path, book: AsymmetryBook) -> dict[str, Path]:
    """The official valuation run file and one per counterfactual variant ("N3", "N4")."""
    source = folder / "book"
    valuation = json.loads((source / "valuation.json").read_bytes())
    _absolute(valuation, source)
    replace = valuation["Inputs"]["Replace"]
    variants_source = Path(replace["ul_variants"]["Path"]).read_bytes()
    inputs = folder / "inputs"
    inputs.mkdir(exist_ok=True)

    def with_guarantee(content: dict[str, Any], setting: str) -> None:
        path = inputs / f"ul_variants_guarantee_{setting}.csv"
        data = guarantee_table(variants_source, GUARANTEE[setting])
        if not path.is_file() or path.read_bytes() != data:
            path.write_bytes(data)
        content["Inputs"]["Replace"]["ul_variants"] = {**replace["ul_variants"], "Path": str(path)}

    official = copy.deepcopy(valuation)
    official["Output_path"] = str(folder / "output" / "official")
    if book.guarantee != "demo":
        with_guarantee(official, book.guarantee)
    if book.dynamic_lapse != "off":
        official["Dynamic_Lapse"] = DYNAMIC_LAPSE[book.dynamic_lapse]
    files = {"official": _write_json(folder / "official.json", official)}
    if book.guarantee in ("demo", "all"):
        variant = copy.deepcopy(official)
        with_guarantee(variant, "off")
        files["N3"] = _write_json(folder / "counterfactual-n3.json", variant)
    if book.dynamic_lapse != "off":
        variant = copy.deepcopy(official)
        variant.pop("Dynamic_Lapse")
        files["N4"] = _write_json(folder / "counterfactual-n4.json", variant)
    return files


def book_lineage(books: AsymmetryBooks, book: AsymmetryBook) -> str:
    return f"{template_lineage(books.product, books.policies, books.seed)}-asym-{book.name}"


def register(
    settings: Settings, books: AsymmetryBooks, book: AsymmetryBook, files: Mapping[str, Path]
) -> dict[str, TemplateRecord]:
    """Register the official template and its counterfactual variants (one lineage, A8)."""
    registry = TemplateRegistry(settings.templates)
    lineage = book_lineage(books, book)
    official = registry.register_run_file(
        files["official"],
        f"{lineage}-official",
        lineage=lineage,
        description=f"Asymmetry book {book.name}: {book.description}",
    )
    records = {"official": official}
    for mechanism in sorted(set(files) - {"official"}):
        records[mechanism] = registry.register_run_file(
            files[mechanism],
            f"{lineage}-cf-{mechanism.lower()}",
            lineage=lineage,
            description=f"Counterfactual of asymmetry book {book.name} without {mechanism}",
            counterfactual_of=official.template_id,
            switches_off=mechanism,
        )
    return records


def digests_of(books: AsymmetryBooks, records: Mapping[str, TemplateRecord]) -> BookDigests:
    official = records["official"]
    policy_table = product_catalog((books.product,))[0].policy_table
    return BookDigests.model_validate(
        {
            "policies": official.inputs[policy_table].sha256,
            "official": official.digest,
            "variants": {m: r.digest for m, r in sorted(records.items()) if m != "official"},
        }
    )


def check_digests(book: AsymmetryBook, found: BookDigests) -> None:
    if book.digests is None:
        raise BookError(
            f"asymmetry book {book.name} has no recorded digests; build the books with "
            "`scripts/build_asymmetry_books.py --record` and commit the dataset"
        )
    if found != book.digests:
        raise BookError(
            f"asymmetry book {book.name} does not match its recorded digests (gap G12: a "
            "regenerated book can differ). Restore the stored book, or rebuild and record the "
            "books again with maintainer approval."
        )


def build_book(
    base: Settings, books: AsymmetryBooks, book: AsymmetryBook, echo: Echo, *, record: bool = False
) -> tuple[Settings, BookDigests]:
    """The book's workspace with its official run(s), checked against its recorded digests
    (idempotent; with `record`, the digests are returned instead of checked)."""
    settings = dataclasses.replace(base, home=base.home / "asymmetry-books" / book.name).ensure()
    index = base.home / "docs-index.duckdb"
    if index.is_file() and not settings.docs_index.exists():
        shutil.copyfile(index, settings.docs_index)  # the commits already indexed
    source = settings.home / "book"
    if not (source / MARKER).is_file():
        shutil.rmtree(source, ignore_errors=True)
        with engine_lock(settings.engine_lock):  # the generator may project opening balances
            generate_demo(source, books.product, books.policies, books.seed)
        (source / MARKER).write_text("generated by avk.api.generate_demo\n", encoding="utf-8")
    files = run_files(settings.home, book)
    records = register(settings, books, book, files)
    found = digests_of(books, records)
    if not record:
        check_digests(book, found)
    service = ValuationEngineService(settings, DEMO_REVIEWER)
    warmup.warm_products(settings, (books.product,))
    worker = EngineWorker(
        settings,
        queue=service.queue,
        store=service.store,
        catalog=service.catalog,
        engine=service.engine,
        limits=service.limits,
    )
    official = records["official"]
    spec = RunSpec(template_id=official.template_id, run_type="Valuation", product=books.product)
    ticket = submit_official(service, spec, f"Official valuation of asymmetry book {book.name}")
    worker.run_pending()
    job = service.get_job(ticket.job_id)
    if isinstance(job, ToolError) or job.state != "completed":
        state = job.message if isinstance(job, ToolError) else job.state
        raise BookError(f"asymmetry book {book.name}: official valuation {state}")
    echo(f"  asymmetry {book.name}: official valuation {ticket.run_ids[0]}")
    if book.capital:
        content = json.loads(files["official"].read_bytes())
        content["Run_Type"] = "StressCapital"
        content["Stress_Set"] = str((source / "stress-source.yaml").resolve())
        content["Output_path"] = str(settings.home / "output" / "capital")
        capital = run_and_ingest(
            settings,
            service.store,
            service.catalog,
            service.engine,
            _write_json(settings.home / "capital.json", content),
            purpose=f"Official stress capital of asymmetry book {book.name}",
            template_id=official.template_id,
            lineage=official.template_lineage,
        )
        echo(f"  asymmetry {book.name}: official stress capital {capital.run_id}")
    ensure_docs_index(settings)
    return settings, found


def named_mechanisms(run: ExampleRun) -> frozenset[str]:
    """The plan 9.3 mechanisms the released answer names: mechanism findings in the final draft
    that are not ruled out, by topic."""
    draft = run.state.get("draft")
    if run.status != "answered" or not isinstance(draft, Draft):
        return frozenset()
    used = set(draft.finding_ids)
    named: set[str] = set()
    for finding in current_findings(run.state):  # type: ignore[arg-type]
        if finding.kind != "mechanism" or ruled_out(finding) or finding.finding_id not in used:
            continue
        named |= {TOPICS[topic] for topic in topics(finding) if topic in TOPICS}
    return frozenset(named)


def mechanism_scores(
    results: Sequence[tuple[AsymmetryBook, frozenset[str], str]],
) -> tuple[Score, Score]:
    """Recall: each mechanism a book must name counts once. Precision: each labelled mechanism
    an answer names counts once, correct when the book must name it (plan section 14)."""
    recall, precision = Score("mechanism_recall"), Score("mechanism_precision")
    for book, named, status in results:
        for mechanism in book.must:
            recall.add(mechanism in named, f"{book.name}: {mechanism} not named ({status})")
        for name in sorted(named):
            if name in book.must:
                precision.add(True, "")
            elif name in book.must_not:
                precision.add(False, f"{book.name}: names {name}, labelled must not")
    return recall, precision


async def mechanism_accuracy(
    base: Settings, books: AsymmetryBooks, echo: Echo, *, live_model: bool = False
) -> tuple[Score, Score, list[ExampleRun]]:
    """Ask Q3 on every stored book and score the mechanisms its answer names."""
    results: list[tuple[AsymmetryBook, frozenset[str], str]] = []
    runs: list[ExampleRun] = []
    for book in books.books:
        settings, _ = build_book(base, books, book, echo)
        example = Example(
            id=f"asymmetry-{book.name}",
            kind="golden",
            question=books.question,
            expect={"workspace": Expect()},
        )
        async with Session(
            requester_settings(settings, live_model=live_model), "workspace"
        ) as session:
            run = await session.run(example)
        runs.append(run)
        named = named_mechanisms(run)
        missing = sorted(set(book.must) - named)
        extra = sorted(named & set(book.must_not))
        echo(
            f"  asymmetry {book.name}: {run.status}, names {sorted(named)}; "
            f"missing {missing}, wrongly named {extra}"
        )
        results.append((book, named, run.status))
    recall, precision = mechanism_scores(results)
    return recall, precision, runs
