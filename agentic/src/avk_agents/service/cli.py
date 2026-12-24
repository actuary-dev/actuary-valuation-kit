"""`avk-agents`: the agent service's command line (WP8; plan sections 12 and 14).

    avk-agents serve [--host 127.0.0.1] [--port 8770] [--transport in_process|stdio] [--world]
                     [--studio-home DIR] [--console-only]
    avk-agents ask "question" [--yes] [--external] [--json]
    avk-agents demo init [--policies 500] [--seed 209] [--product UNIT_LINKED ...]
    avk-agents index-docs [--commit REV]
    avk-agents warmup [--product UNIT_LINKED ...]
    avk-agents evals [--suite all|numeric|gates|latency] [--out report.json]
    avk-agents dev-issuer [--serve]  (development only: demo OAuth keys and tokens)
    avk-agents mcp actuarial-data|valuation-engine|methodology-docs [--transport stdio|http]
    avk-agents db init [--grant LOGIN_ROLE ...]
    avk-agents db copy --from-home DIR
    avk-agents runstore push --from-home DIR
    avk-agents runstore verify

Settings come from the environment (`Settings.from_env`: `AVK_AGENTS_HOME`, `AVK_AGENTS_REPO`,
`AVK_AGENTS_ENGINE_LOCK`, `AVK_AGENTS_MODEL_PROVIDER`, ...). `ask` runs the graph in process
and prints the rendered answer and its audit; with `--yes` it answers every decision card
with its default (a reviewer decides compute, overrides and release), otherwise it stops at
the first card and says how to decide it in the service.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from avk_agents.config import Settings
from avk_agents.schemas.selection import RunSelection
from avk_agents.schemas.service import AskRequest, PendingInterrupt, ResumeRequest, ThreadView
from avk_agents.schemas.tools import Principal

if TYPE_CHECKING:
    from fastapi import FastAPI

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8770
SERVERS = ("actuarial-data", "valuation-engine", "methodology-docs")
CLI_REVIEWER = Principal(user_id="cli-reviewer", role="reviewer")


def ensure_docs_index(settings: Settings) -> str | None:
    """Index the checkout's commit when it is not indexed yet (citations resolve against it).
    A remote docs server (`AVK_AGENTS_MCP_DOCS_URL`) indexes its own checkout (WP19)."""
    if "docs" in settings.remote_mcp.urls or not settings.in_checkout:
        return None
    from avk_agents.mcp_servers.methodology_docs.indexer import (
        DocsIndexError,
        PassageIndex,
        build_index,
        resolve_commit,
    )

    try:
        commit = resolve_commit(settings.repo_root)
    except DocsIndexError:
        return None
    if settings.docs_index.exists() and PassageIndex(settings.docs_index).has_commit(commit):
        return commit
    return build_index(settings, commit)


# serve -------------------------------------------------------------------------------------


def _studio_home() -> Path:
    """The Studio's own default folder, unless `AVK_STUDIO_HOME` names another."""
    return Path(os.environ.get("AVK_STUDIO_HOME") or Path.home() / "avk-studio")


LOOPBACK = ("127.0.0.1", "localhost", "::1")


def serve(
    settings: Settings,
    host: str,
    port: int,
    transport: str,
    *,
    world: bool = False,
    studio_home: Path | None = None,
    console_only: bool = False,
) -> int:
    """The Studio at /, the Console at /console and the assistant. The Studio answers one person
    on their own computer, so another host, or `--world`, serves the Console alone at /."""
    import uvicorn

    if world:
        # The invented demo world of the agent tests instead of the MCP servers: no engine, no
        # network (a review sample built with `scripts/build_review_sample.py`; WP14).
        from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway

        from .app import create_app
        from .wiring import StaticGateway

        offline = dataclasses.replace(settings, model_provider="offline", engine_lock=None)
        tools = StaticGateway(WorldGateway(DemoWorld()))
        app = create_app(offline, worker=False, tools=tools)
        uvicorn.run(app, host=host, port=port, log_level="info")
        return 0

    def load() -> None:
        from . import app  # noqa: F401  (loading it is the slow part)

        ensure_docs_index(settings)

    def make() -> FastAPI:
        from .app import create_app

        return create_app(settings, transport="stdio" if transport == "stdio" else "in_process")

    if host in LOOPBACK and not console_only:
        from avk_agents.assistant.site import opened_site

        from .later import later

        home = studio_home or _studio_home()
        app, link = opened_site(home, later(load, make), host, port)
        print(f"AVK Studio with the assistant: {link}")
        print("The Agent Console is at /console once that page is open.")
    else:
        load()
        app = make()
    uvicorn.run(app, host=host, port=port, log_level="info", loop=_uvicorn_loop(settings))
    return 0


def _uvicorn_loop(settings: Settings) -> str:
    """The selector loop on Windows when the stores are in Postgres (psycopg needs it)."""
    if not settings.database_url:
        return "auto"
    from avk_agents.storage.postgres import uvicorn_loop

    return uvicorn_loop(settings.database_url)


# ask ---------------------------------------------------------------------------------------


def default_decision(card: PendingInterrupt) -> tuple[str, dict[str, Any], Principal | None]:
    """(decision, value, decider) for `--yes`; None as decider keeps the requester."""
    allowed = card.allowed_decisions
    if card.kind == "clarify_scope":
        options = card.payload.get("interpretations") or []
        chosen = next((o for o in options if o.get("default")), options[0] if options else {})
        key = chosen.get("key") or chosen.get("id") or chosen.get("choice") or ""
        return "choice", {"choice": str(key)}, None
    if card.kind == "release_answer":
        return "release", {}, CLI_REVIEWER
    if "approve" in allowed:
        return "approve", {}, CLI_REVIEWER
    return allowed[0], {}, CLI_REVIEWER


def render_view(view: ThreadView) -> str:
    lines = [f"status: {view.summary.status}  verdict: {view.summary.verdict or '-'}"]
    if view.answer is not None:
        lines += ["", view.answer.markdown]
    elif view.draft is not None:
        lines += ["", view.draft.markdown]
    if view.audit is not None:
        lines += ["", f"audit: {view.audit.verdict} (attempt {view.audit.attempt})"]
        for check in view.audit.checks:
            mark = "pass" if check.passed else "FAIL"
            lines.append(f"  {check.check} {mark}  {check.detail}")
    for card in view.pending:
        lines += [
            "",
            f"waiting for: {card.kind} - {card.title}",
            f"  decide with POST /api/threads/{card.thread_id}/resume "
            f'{{"interrupt_id": "{card.interrupt_id}", "decision": "<one of '
            f'{", ".join(card.allowed_decisions)}>"}}',
        ]
    return "\n".join(lines)


async def ask_async(
    settings: Settings,
    question: str,
    *,
    yes: bool,
    external: bool,
    max_decisions: int = 12,
    selection: RunSelection | None = None,
) -> ThreadView:
    from .threads import ThreadManager
    from .wiring import Wiring

    wiring = Wiring(settings)
    manager = ThreadManager(wiring)
    await manager.start()
    try:
        requester = settings.principal
        tags = ("external",) if external else ()
        summary = await manager.ask(
            AskRequest(question=question, tags=tags, selection=selection), requester
        )
        summary = await manager.wait(summary.thread_id)
        for _ in range(max_decisions):
            if summary.status != "awaiting_human" or not yes:
                break
            view = await manager.view(summary.thread_id, requester.role)
            if not view.pending:
                break
            card = view.pending[0]
            decision, value, decider = default_decision(card)
            await manager.resume(
                summary.thread_id,
                ResumeRequest.model_validate(
                    {"interrupt_id": card.interrupt_id, "decision": decision, "value": value}
                ),
                decider or requester,
            )
            summary = await manager.wait(summary.thread_id)
        return await manager.view(summary.thread_id, requester.role)
    finally:
        await manager.close()
        await wiring.close()


def ask(
    settings: Settings,
    question: str,
    yes: bool,
    external: bool,
    as_json: bool,
    selection: RunSelection | None = None,
) -> int:
    ensure_docs_index(settings)
    view = asyncio.run(
        ask_async(settings, question, yes=yes, external=external, selection=selection),
        loop_factory=_loop_factory(settings),
    )
    if as_json:
        print(view.model_dump_json(indent=2))
    else:
        print(render_view(view))
    return 0 if view.summary.status in ("answered", "awaiting_human") else 1


def _loop_factory(settings: Settings) -> Any:
    """`asyncio.run`'s loop factory: the selector loop on Windows with Postgres, else None."""
    if not settings.database_url:
        return None
    from avk_agents.storage.postgres import loop_factory

    return loop_factory(settings.database_url)


# db (WP18; plan sections 8.5 and 12) -------------------------------------------------------

DB_HELP = """Postgres storage for the checkpoints, the evidence ledger, the job queue, the thread
summaries and the review records.

Both commands read the database from AVK_AGENTS_DATABASE_URL and never print its password.
`init` creates the schema, the application role and every table; run it again after an upgrade.
`copy` moves a local workspace's ledger (row for row, hashes unchanged), job history, thread
summaries and review records (hashes unchanged) into Postgres, then verifies every hash chain
and every copied summary. Checkpoints stay behind: a thread paused in the workspace cannot
resume from Postgres."""


def db(settings: Settings, args: argparse.Namespace) -> int:
    if not settings.database_url:
        print("AVK_AGENTS_DATABASE_URL is not set.", file=sys.stderr)
        return 2
    from avk_agents.storage.postgres import DatabaseNotReady, describe

    url = settings.database_url
    try:
        if args.db_command == "init":
            from avk_agents.agents.checkpoint import postgres_checkpointer
            from avk_agents.storage.bootstrap import init_database

            report: Any = init_database(url, grant=tuple(args.grant or ()))

            async def checkpoints() -> None:
                async with postgres_checkpointer(url):
                    pass

            asyncio.run(checkpoints(), loop_factory=_loop_factory(settings))
            print(json.dumps({**dataclasses.asdict(report), "checkpoints": "ready"}, indent=2))
            return 0
        from avk_agents.governance.reviews import reviews_path
        from avk_agents.storage.copy import CopyRefused, copy_workspace

        from .storage import THREADS_FILE

        source = Settings.from_env(home=args.from_home)
        try:
            report = copy_workspace(
                source.ledger_db,
                source.jobs_db,
                url,
                threads_db=source.home / THREADS_FILE,
                reviews_db=reviews_path(source),
            )
        except CopyRefused as refused:
            print(f"db copy refused: {refused}", file=sys.stderr)
            return 1
    except DatabaseNotReady as error:
        print(f"db {args.db_command} failed: {error}", file=sys.stderr)
        return 1
    except Exception as error:  # a driver error can quote its connection string
        print(
            f"db {args.db_command} failed against {describe(url)}: {type(error).__name__}",
            file=sys.stderr,
        )
        return 1
    print(json.dumps(dataclasses.asdict(report), indent=2))
    return 0 if report.verified else 1


RUNSTORE_HELP = """Object storage for stored runs (WP22; plan section 12).

Both commands read the bucket from AVK_AGENTS_OBJECT_STORE_URL (s3://bucket/prefix), the
endpoint from AVK_AGENTS_OBJECT_STORE_ENDPOINT or AWS_ENDPOINT_URL, and credentials from the
usual S3 variables, which they never print. `push` uploads a local workspace's runs (with
their captured inputs), derived artefacts and run specs write-once, announces the runs in the
run manifest when AVK_AGENTS_DATABASE_URL is set, then re-hashes what it pushed. `verify`
re-hashes everything committed in the bucket. Each exits 1 on any refusal or mismatch."""


def runstore(settings: Settings, args: argparse.Namespace) -> int:
    if not settings.object_store_url:
        print("AVK_AGENTS_OBJECT_STORE_URL is not set.", file=sys.stderr)
        return 2
    from avk_agents.catalog.object_store import describe
    from avk_agents.catalog.transfer import push_workspace, verify_bucket

    try:
        if args.runstore_command == "push":
            report = push_workspace(settings, args.from_home.resolve())
        else:
            report = verify_bucket(settings)
    except Exception as error:  # a client error can quote its request; print the class only
        print(
            f"runstore {args.runstore_command} failed against {describe(settings)}: "
            f"{type(error).__name__}",
            file=sys.stderr,
        )
        return 1
    print(json.dumps(report.as_dict(), indent=2))
    return 0 if report.ok else 1


# demo, docs, warmup, evals, mcp ----------------------------------------------------------


def demo_init(settings: Settings, args: argparse.Namespace) -> int:
    from .demo import DEMO_PRODUCTS, DemoError, init_demo

    try:
        report = init_demo(
            settings,
            policies=args.policies,
            seed=args.seed,
            products=tuple(args.product or DEMO_PRODUCTS),
            saved=not args.no_saved,
            docs=not args.no_docs,
            echo=lambda message: print(message, file=sys.stderr),
        )
    except DemoError as error:
        print(f"demo init failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, default=str))
    return 0


def index_docs(settings: Settings, commit: str | None) -> int:
    from avk_agents.mcp_servers.methodology_docs.indexer import build_index

    print(build_index(settings, commit))
    return 0


def warmup(settings: Settings, products: Sequence[str]) -> int:
    from avk_agents.jobs.warmup import warm_products

    from .demo import DEMO_PRODUCTS

    identities = warm_products(settings, products or DEMO_PRODUCTS)
    for code, identity in sorted(identities.items()):
        print(f"{code} {identity[:16]}")
    return 0


def evals(argv: Sequence[str]) -> int:
    from avk_agents.evals.run import main as run_evals

    return run_evals(list(argv))


def run_experiment(spec_path: Path, home: Path, *, live_model: bool) -> int:
    from yaml import YAMLError

    from avk_agents.evals.experiments import ExperimentStore, read_spec

    try:
        store = ExperimentStore(Settings.from_env(home=home))
        spec, files = read_spec(spec_path)
        prepared = store.prepare(spec, files, allow_engine=True, live_model=live_model)
    except (OSError, ValueError, YAMLError) as error:
        print(f"Experiment rejected: {error}", file=sys.stderr)
        return 2
    detail = store.run(prepared)
    print(prepared.directory)
    if detail.pairwise is None:
        print(detail.summary.error, file=sys.stderr)
        return 2
    print("No regression" if detail.pairwise.no_regression else "Regression")
    return 0 if detail.pairwise.no_regression else 1


def mcp(name: str, transport: str, host: str, port: int | None, path: str = "/mcp") -> int:
    if transport == "http":
        # The server's own entry point: bearer checks and a principal per request (WP19).
        if name == "actuarial-data":
            from avk_agents.mcp_servers.actuarial_data.server import main as server_main
        elif name == "valuation-engine":
            from avk_agents.mcp_servers.valuation_engine.server import main as server_main
        else:
            from avk_agents.mcp_servers.methodology_docs.server import main as server_main

        argv = ["--transport", "http", "--host", host, "--path", path]
        server_main(argv + (["--port", str(port)] if port is not None else []))
        return 0

    settings = Settings.from_env()
    server: Any
    if name == "actuarial-data":
        from avk_agents.mcp_servers.actuarial_data.server import build_server as data

        server = data(settings)
    elif name == "valuation-engine":
        from avk_agents.mcp_servers.valuation_engine.server import build_server as engine

        server = engine(settings)
    else:
        from avk_agents.mcp_servers.methodology_docs.server import build_server as docs

        server = docs(settings)
    server.run(transport="stdio", show_banner=False)
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="avk-agents", description=__doc__.split("\n\n")[0])
    commands = root.add_subparsers(dest="command", required=True)

    p = commands.add_parser("serve", help="run the HTTP service and the frontend")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--transport", choices=("in_process", "stdio"), default="in_process")
    p.add_argument("--world", action="store_true", help="serve the invented demo world")
    p.add_argument(
        "--studio-home",
        type=Path,
        help="folder of the Studio's books and runs (default AVK_STUDIO_HOME, or ~/avk-studio)",
    )
    p.add_argument(
        "--console-only",
        action="store_true",
        help="serve the Agent Console at / without the Studio and the assistant",
    )

    p = commands.add_parser("ask", help="answer one question and print it with its audit")
    p.add_argument("question")
    p.add_argument("--product")
    p.add_argument("--opening")
    p.add_argument("--closing")
    p.add_argument("--yes", action="store_true", help="decide every card with its default")
    p.add_argument("--external", action="store_true", help="require a reviewer release")
    p.add_argument("--json", action="store_true", help="print the thread view as JSON")

    demo = commands.add_parser("demo", help="the invented demo workspace")
    demo_commands = demo.add_subparsers(dest="demo_command", required=True)
    p = demo_commands.add_parser("init", help="build or confirm the demo workspace")
    p.add_argument("--policies", type=int, default=500)
    p.add_argument("--seed", type=int, default=209)
    p.add_argument("--product", action="append")
    p.add_argument("--no-saved", action="store_true")
    p.add_argument("--no-docs", action="store_true")

    p = commands.add_parser("index-docs", help="index the methodology documents of a commit")
    p.add_argument("--commit")

    p = commands.add_parser("warmup", help="compile the products' valuation kernels")
    p.add_argument("--product", action="append")

    commands.add_parser("evals", help="run the evaluation suite", add_help=False)

    experiment = commands.add_parser("experiment", help="compare a tuning change")
    actions = experiment.add_subparsers(dest="experiment_command", required=True)
    p = actions.add_parser("run", help="run a tuning experiment from YAML")
    p.add_argument("spec", type=Path)
    p.add_argument("--home", type=Path, required=True)
    p.add_argument("--live-model", action="store_true", help="use the configured model provider")

    database = commands.add_parser(
        "db",
        help="Postgres storage: create the schema, copy a workspace",
        description=DB_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    db_commands = database.add_subparsers(dest="db_command", required=True)
    p = db_commands.add_parser(
        "init", help="create the schema, the role and every table (idempotent)"
    )
    p.add_argument(
        "--grant",
        action="append",
        metavar="LOGIN_ROLE",
        help="also let this login role act as the application role (repeatable)",
    )
    p = db_commands.add_parser(
        "copy",
        help="copy a workspace's ledger, jobs, threads and reviews (checkpoints stay behind)",
        description=DB_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--from-home", type=Path, required=True, metavar="DIR")

    stored = commands.add_parser(
        "runstore",
        help="object storage: push a workspace's runs, verify the bucket",
        description=RUNSTORE_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    runstore_commands = stored.add_subparsers(dest="runstore_command", required=True)
    p = runstore_commands.add_parser(
        "push", help="upload a workspace's runs, artefacts and run specs, then verify them"
    )
    p.add_argument("--from-home", type=Path, required=True, metavar="DIR")
    runstore_commands.add_parser(
        "verify", help="re-hash every committed run in the bucket against its digests"
    )

    p = commands.add_parser("mcp", help="serve one MCP server")
    p.add_argument("server", choices=SERVERS)
    p.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument(
        "--port", type=int, help="HTTP port (default: data 8771, engine 8772, docs 8773)"
    )
    p.add_argument("--path", default="/mcp", help="HTTP path of the MCP endpoint")

    p = commands.add_parser(
        "dev-issuer",
        help="DEVELOPMENT ONLY: demo signing key, JWKS and short-lived tokens",
        description=(
            "Development only; refused unless AVK_AGENTS_ENV is unset or 'dev'. Creates a signing "
            "key and one OAuth client per demo user under AVK_AGENTS_HOME/dev-issuer (never "
            "commit it), then writes five-minute tokens for the demo users, or with --serve "
            "serves the JWKS and a client-credentials token endpoint."
        ),
    )
    p.add_argument("--serve", action="store_true", help="serve the JWKS and the token endpoint")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=8774)
    return root


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["evals"]:
        return evals(arguments[1:])
    args = parser().parse_args(arguments)
    if args.command == "mcp":
        return mcp(args.server, args.transport, args.host, args.port, args.path)
    if args.command == "experiment":
        return run_experiment(args.spec, args.home, live_model=args.live_model)
    settings = Settings.from_env()
    if args.command == "dev-issuer":
        from .dev_issuer import run

        return run(
            settings,
            serve=args.serve,
            host=args.host,
            port=args.port,
            credentials=settings.remote_mcp.credentials_file,
        )
    if args.command == "serve":
        return serve(
            settings,
            args.host,
            args.port,
            args.transport,
            world=args.world,
            studio_home=args.studio_home,
            console_only=args.console_only,
        )
    if args.command == "ask":
        from pydantic import ValidationError

        from .threads import ThreadError

        selection = None
        if any(v is not None for v in (args.product, args.opening, args.closing)):
            if not all((args.product, args.opening, args.closing)):
                parser().error("Supply --product, --opening and --closing together.")
            try:
                selection = RunSelection(
                    kind="run_pair",
                    product=args.product,
                    opening_run_id=args.opening,
                    closing_run_id=args.closing,
                )
            except ValidationError:
                parser().error("Supply valid run ids.")
        try:
            return ask(settings, args.question, args.yes, args.external, args.json, selection)
        except ThreadError as error:
            print(error.message, file=sys.stderr)
            return 1
    if args.command == "demo":
        return demo_init(settings, args)
    if args.command == "index-docs":
        return index_docs(settings, args.commit)
    if args.command == "warmup":
        return warmup(settings, args.product or ())
    if args.command == "db":
        return db(settings, args)
    if args.command == "runstore":
        return runstore(settings, args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
