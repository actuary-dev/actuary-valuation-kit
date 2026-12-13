"""Planted-driver books on the engine (plan section 14, dataset 2).

Each book is the invented demo book with exactly one controlled change between its opening
and closing valuations (`catalog.templates.planted_templates`), in a workspace of its own so
that the scope finds only its two official runs. The official valuations run through the
valuation-engine service and its worker, one run at a time under the engine lock, as in
`avk-agents demo init`. The chained AoC the agent then requests must rank the step that
carries the change first: the driver is known by construction.
"""

from __future__ import annotations

import dataclasses
import shutil
from collections.abc import Callable

from avk_agents.catalog.templates import planted_templates
from avk_agents.config import Settings
from avk_agents.jobs import warmup
from avk_agents.jobs.lock import engine_lock
from avk_agents.jobs.worker import EngineWorker
from avk_agents.mcp_servers.valuation_engine.service import ValuationEngineService
from avk_agents.schemas.engine import RunSpec
from avk_agents.schemas.tools import ToolError
from avk_agents.service.cli import ensure_docs_index
from avk_agents.service.demo import DEMO_REVIEWER, DemoError, submit_official

from .datasets import Example, Expect, PlantedBook, PlantedBooks
from .driver import ExampleRun, Session, requester_settings
from .evaluators import Score, primary_driver

Echo = Callable[[str], None]


def build_book(base: Settings, books: PlantedBooks, book: PlantedBook, echo: Echo) -> Settings:
    """The book's workspace with its official opening and closing valuations (idempotent)."""
    settings = dataclasses.replace(base, home=base.home / "planted-books" / book.change).ensure()
    index = base.home / "docs-index.duckdb"
    if index.is_file() and not settings.docs_index.exists():
        shutil.copyfile(index, settings.docs_index)  # the commits already indexed
    service = ValuationEngineService(settings, DEMO_REVIEWER)
    warmup.warm_products(settings, (books.product,))
    with engine_lock(settings.engine_lock):  # the generator may project opening balances
        templates = planted_templates(
            settings,
            books.product,
            book.change,
            policies=books.policies,
            seed=books.seed,
            interest_shift=book.interest_shift,
            lapse_multiplier=book.lapse_multiplier,
            roll_forward=book.roll_forward,
        )
    worker = EngineWorker(
        settings,
        queue=service.queue,
        store=service.store,
        catalog=service.catalog,
        engine=service.engine,
        limits=service.limits,
    )
    for kind in ("opening", "closing"):
        spec = RunSpec(
            template_id=templates[kind].template_id, run_type="Valuation", product=books.product
        )
        ticket = submit_official(
            service, spec, f"Official {kind} valuation of the planted {book.change} book"
        )
        worker.run_pending()
        job = service.get_job(ticket.job_id)
        if isinstance(job, ToolError) or job.state != "completed":
            state = job.message if isinstance(job, ToolError) else job.state
            raise DemoError(f"planted book {book.change}: {kind} valuation {state}")
        echo(f"  planted {book.change}: official {kind} valuation {ticket.run_ids[0]}")
    ensure_docs_index(settings)
    return settings


def ranked_driver(run: ExampleRun) -> str | None:
    """The step the driver ranking put first, read from the ranking's labelled evidence."""
    for item in run.view.evidence:
        filters = item.filters
        if filters.get("primary") in ("true", "True") and filters.get("driver"):
            return filters["driver"]
        if filters.get("rank") == "1" and filters.get("driver"):
            return filters["driver"]
    return None


async def driver_accuracy(
    base: Settings, books: PlantedBooks, echo: Echo, *, live_model: bool = False
) -> tuple[Score, list[ExampleRun]]:
    score, runs = Score("driver_accuracy"), []
    for book in books.books:
        settings = build_book(base, books, book, echo)
        example = Example(
            id=f"planted-{book.change}",
            kind="golden",
            question=books.question,
            # No card is expected: each step of a one-change chain is one of the book's two
            # official runs, so the AoC deduplicates to stored results (plan section 5).
            expect={"workspace": Expect(driver=book.driver)},
        )
        async with Session(
            requester_settings(settings, live_model=live_model), "workspace"
        ) as session:
            run = await session.run(example)
        runs.append(run)
        named, ranked = primary_driver(run), ranked_driver(run)
        echo(f"  planted {book.change}: {run.status}, names {named!r}, ranks {ranked!r} first")
        score.add(
            named == book.driver and ranked in (None, book.driver),
            f"{book.change}: planted {book.driver!r}, answer names {named!r}, "
            f"ranking puts {ranked!r} first ({run.status})",
        )
    return score, runs
