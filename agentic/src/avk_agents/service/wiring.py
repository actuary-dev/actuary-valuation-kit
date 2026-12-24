"""Service wiring: servers, gateway, ledger, verifier, models and checkpointer (WP8).

Plan sections 4, 6, 8.3 and 12; interfaces.md sections 4 to 7. `Wiring` builds, for the agent
service and the command line:

- the three MCP servers, in process (FastMCP instances over in-memory clients) or as stdio
  commands (`avk-data-mcp`, `avk-engine-mcp`, `avk-docs-mcp`, resolved beside the interpreter);
- `PrincipalGateway`, the graph's `ToolGateway`: one `FastMCPGateway` per principal, because
  the servers filter by their principal (entitlements, G-9) and approvals bind to it (5.2).
  Calls run as the thread's requester; `valuation-engine/issue_approval` runs as the person who
  decided the approval card, so a reviewer's approval is issued by a reviewer principal;
- the ledger (append-only, hash-chained): a `DuckDBLedger` at `Settings.ledger_db`, or a
  `PostgresLedger` when `Settings.database_url` is set (WP18, plan section 12);
- the `ModelFactory` (offline deterministic mode unless a provider is configured);
- the engine worker (one thread, one run at a time under `Settings.engine_lock`);
- the checkpointer: `AsyncSqliteSaver` at `Settings.checkpoints_db`, or `AsyncPostgresSaver`
  when `Settings.database_url` is set; the worker's job queue follows the same setting. With
  the URL set, `start` refuses to run without `AVK_AGENTS_SIGNING_KEY_FILE`, the approval key
  every replica shares (WP21, `jobs.approvals.require_shared_key`).

The verifier is the graph's default `GatewayVerifier` over the same gateway, so A3 and A4
re-read and recompute through the servers as the thread's requester.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator, Mapping
from contextlib import AsyncExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, Any, Literal, Protocol

from langgraph.checkpoint.base import BaseCheckpointSaver

from avk_agents.agents.checkpoint import checkpointer_for
from avk_agents.agents.gateway import FastMCPGateway, StdioServer, ToolCallFailed
from avk_agents.agents.models import ModelFactory
from avk_agents.agents.runtime import AgentRuntime, EventSink
from avk_agents.agents.tools import DATA, DOCS, ENGINE
from avk_agents.config import Settings
from avk_agents.governance.ledger_store import LedgerStore, open_ledger
from avk_agents.mcp_servers import SERVER_ENTRY_POINTS, entry_point
from avk_agents.schemas.provenance import canonical_json
from avk_agents.schemas.service import ServerInfo
from avk_agents.schemas.tools import Principal, ToolError

from .mcp_tokens import (
    PrincipalAuth,
    TokenProvider,
    TransportFactory,
    default_transport,
    mcp_client_factory,
    token_provider,
    tool_error,
)

if TYPE_CHECKING:
    from avk_agents.jobs.decisions import DecisionBook

Transport = Literal["in_process", "stdio", "http"]
SERVERS: tuple[str, ...] = (DATA, ENGINE, DOCS)
HTTP_KEYS = {DATA: "data", ENGINE: "engine", DOCS: "docs"}
SERVER_VERSION = "1.0.0"

# Who the current task acts for. The thread manager sets both around every graph step.
ACTING: ContextVar[Principal | None] = ContextVar("avk_acting_principal", default=None)
APPROVER: ContextVar[Principal | None] = ContextVar("avk_approving_principal", default=None)
APPROVAL_TOOLS = frozenset({(ENGINE, "issue_approval")})


@contextmanager
def acting_as(principal: Principal, approver: Principal | None = None) -> Iterator[None]:
    """Route the tool calls of this task (and the tasks it starts) as `principal`."""
    acting = ACTING.set(principal)
    approving = APPROVER.set(approver)
    try:
        yield
    finally:
        APPROVER.reset(approving)
        ACTING.reset(acting)


def principal_key(principal: Principal) -> str:
    return canonical_json(principal.model_dump(mode="json")).decode()


def principal_environment(settings: Settings, principal: Principal) -> dict[str, str]:
    """The environment a stdio server needs to serve `principal` on this workspace."""
    env = {
        key: value
        for key, value in os.environ.items()
        if key.startswith(("AVK_", "NUMBA_", "SYSTEMROOT", "PATH", "TEMP", "TMP", "USERPROFILE"))
        or key in ("HOME", "LOCALAPPDATA", "APPDATA", "UV_LINK_MODE")
    }
    for key in ("AVK_AGENTS_MCP_TOKEN_FILE", "AVK_AGENTS_MCP_CLIENT_CREDENTIALS_FILE"):
        env.pop(key, None)
    env.update(
        {
            "AVK_AGENTS_HOME": str(settings.home),
            "AVK_AGENTS_REPO": str(settings.repo_root),
            "AVK_AGENTS_USER": principal.user_id,
            "AVK_AGENTS_ROLE": principal.role,
            "AVK_AGENTS_MODEL_PROVIDER": "offline",
            "AVK_AGENTS_ENGINE_WORKER": "0",  # the service runs the one worker
            "FASTMCP_CHECK_FOR_UPDATES": "off",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    if principal.products is not None:
        env["AVK_AGENTS_PRODUCTS"] = ",".join(principal.products)
    else:
        env.pop("AVK_AGENTS_PRODUCTS", None)
    if settings.governance_store is not None:
        env["AVK_AGENTS_GOVERNANCE_STORE"] = str(settings.governance_store)
    if settings.engine_lock is not None:
        env["AVK_AGENTS_ENGINE_LOCK"] = str(settings.engine_lock)
    if settings.signing_key_file is not None:
        env["AVK_AGENTS_SIGNING_KEY_FILE"] = str(settings.signing_key_file)
    return env


def stdio_servers(settings: Settings, principal: Principal) -> dict[str, StdioServer]:
    env = principal_environment(settings, principal)
    servers: dict[str, StdioServer] = {}
    for name in SERVERS:
        command = entry_point(SERVER_ENTRY_POINTS[name])
        if command is None:
            raise RuntimeError(f"the {SERVER_ENTRY_POINTS[name]} entry point is not installed")
        servers[name] = StdioServer(command=command, env=env, cwd=str(settings.home))
    return servers


@dataclass
class InProcessServers:
    """One principal's in-process services and their FastMCP servers."""

    principal: Principal
    services: dict[str, Any]
    servers: dict[str, Any]


def in_process_servers(settings: Settings, principal: Principal) -> InProcessServers:
    from avk_agents.mcp_servers.actuarial_data.server import build_server as data_server
    from avk_agents.mcp_servers.actuarial_data.service import ActuarialDataService
    from avk_agents.mcp_servers.methodology_docs.indexer import DocsIndexError, resolve_commit
    from avk_agents.mcp_servers.methodology_docs.server import build_server as docs_server
    from avk_agents.mcp_servers.methodology_docs.service import MethodologyDocsService
    from avk_agents.mcp_servers.valuation_engine.server import build_server as engine_server
    from avk_agents.mcp_servers.valuation_engine.service import ValuationEngineService

    scoped = settings.with_principal(principal)
    try:
        commit: str | None = resolve_commit(settings.repo_root)
    except DocsIndexError:
        commit = None
    data = ActuarialDataService(scoped, principal)
    engine = ValuationEngineService(scoped, principal)
    docs = MethodologyDocsService(scoped, principal, default_commit=commit)
    return InProcessServers(
        principal=principal,
        services={DATA: data, ENGINE: engine, DOCS: docs},
        servers={
            DATA: data_server(scoped, principal, service=data),
            ENGINE: engine_server(scoped, principal, service=engine),
            DOCS: docs_server(scoped, principal, service=docs),
        },
    )


@dataclass
class _Held:
    gateway: FastMCPGateway
    task: asyncio.Task[None]
    stop: asyncio.Event
    local: InProcessServers | None


class PrincipalGateway:
    """The graph's `ToolGateway`, one connected `FastMCPGateway` per principal.

    Each gateway is opened and closed inside its own long-lived task, because an in-memory
    FastMCP client runs its server in a task group that must exit in the task that entered it.
    """

    def __init__(
        self,
        settings: Settings,
        transport: Transport = "in_process",
        *,
        default: Principal | None = None,
        timeout: float = 120.0,
        http_transport: TransportFactory = default_transport,
    ) -> None:
        self.settings = settings
        self.transport = transport
        self.default = default or settings.principal
        self.timeout = timeout
        self.http_transport = http_transport
        self.http_urls = {
            name: settings.remote_mcp.urls[key]
            for name, key in HTTP_KEYS.items()
            if key in settings.remote_mcp.urls
        }
        if transport == "http" and len(self.http_urls) != len(SERVERS):
            raise ValueError("explicit HTTP transport requires URLs for all three MCP servers")
        self.tokens: TokenProvider | None = (
            token_provider(settings.remote_mcp, http_transport) if self.http_urls else None
        )
        self._held: dict[str, _Held] = {}
        self._opening: dict[str, asyncio.Future[_Held]] = {}

    def principal_for(self, server: str, tool: str) -> Principal:
        if (server, tool) in APPROVAL_TOOLS and APPROVER.get() is not None:
            approver = APPROVER.get()
            assert approver is not None
            return approver
        return ACTING.get() or self.default

    async def _hold(
        self,
        gateway: FastMCPGateway,
        ready: asyncio.Future[None],
        stop: asyncio.Event,
    ) -> None:
        try:
            async with gateway:
                ready.set_result(None)
                await stop.wait()
        except BaseException as error:  # connection failures reach the caller
            if not ready.done():
                ready.set_exception(error)
            raise

    async def _open(self, principal: Principal) -> _Held:
        local: InProcessServers | None = None
        targets: Mapping[str, Any]
        if self.transport == "stdio" and not self.http_urls:
            targets = stdio_servers(self.settings, principal)
        elif not self.http_urls:
            local = in_process_servers(self.settings, principal)
            targets = local.servers
        else:
            targets = self._remote_targets(principal)
        gateway = FastMCPGateway(targets, timeout=self.timeout)
        ready: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        stop = asyncio.Event()
        task = asyncio.create_task(
            self._hold(gateway, ready, stop), name=f"mcp-{principal.user_id}"
        )
        try:
            await ready
        except BaseException:
            task.cancel()  # a cancelled open must not leave the holding task behind
            await asyncio.gather(task, return_exceptions=True)
            raise
        return _Held(gateway=gateway, task=task, stop=stop, local=local)

    def _remote_targets(self, principal: Principal) -> dict[str, Any]:
        """Streamable HTTP clients for the servers with a URL, each request carrying a token for
        `principal`; the servers without one use the selected local transport (plan 12)."""
        from fastmcp import Client
        from fastmcp.client.transports import StreamableHttpTransport

        assert self.tokens is not None
        targets: dict[str, Any] = {}
        local = [name for name in SERVERS if name not in self.http_urls]
        if local and self.transport == "stdio":
            stdio = stdio_servers(self.settings, principal)
            targets.update((name, stdio[name]) for name in local)
        elif local:
            servers = in_process_servers(self.settings, principal).servers
            targets.update((name, servers[name]) for name in local)
        for name, url in self.http_urls.items():
            targets[name] = Client(
                StreamableHttpTransport(
                    url,
                    auth=PrincipalAuth(self.tokens, HTTP_KEYS[name], principal),
                    httpx_client_factory=mcp_client_factory(self.http_transport, self.timeout),
                ),
                timeout=self.timeout,
            )
        return targets

    async def held(self, principal: Principal) -> _Held:
        key = principal_key(principal)
        current = self._held.get(key)
        if current is not None and self.http_urls and not current.gateway.connected():
            # A remote server restarted or the network dropped: reopen this principal's clients.
            if self._held.pop(key, None) is current:
                current.stop.set()
                await asyncio.gather(current.task, return_exceptions=True)
        if key in self._held:
            return self._held[key]
        pending = self._opening.get(key)
        if pending is None:
            pending = asyncio.get_running_loop().create_future()
            self._opening[key] = pending
            try:
                held = await self._open(principal)
            except BaseException as error:
                pending.set_exception(error)
                pending.exception()  # the waiters, if any, re-raise it; none is not an error
                del self._opening[key]
                raise
            self._held[key] = held
            pending.set_result(held)
            del self._opening[key]
            return held
        return await asyncio.shield(pending)  # one waiter's cancellation must not cancel it

    async def gateway_for(self, principal: Principal) -> FastMCPGateway:
        return (await self.held(principal)).gateway

    def services_for(self, principal: Principal) -> dict[str, Any] | None:
        """The in-process services of an opened principal (None over stdio)."""
        held = self._held.get(principal_key(principal))
        return held.local.services if held is not None and held.local is not None else None

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any:
        principal = self.principal_for(server, tool)
        remote = server in self.http_urls
        try:
            gateway = await self.gateway_for(principal)
        except Exception as error:
            refusal = tool_error(server, tool, error) if self.http_urls else None
            raise ToolCallFailed(
                refusal
                or ToolError(
                    code="unavailable",
                    message=f"the {server} server could not be reached: {type(error).__name__}",
                    retryable=True,
                    tool=f"{server}/{tool}",
                )
            ) from (None if self.http_urls else error)
        if not remote:
            return await gateway.call(server, tool, arguments)
        try:
            return await gateway.call(server, tool, arguments)
        except ToolCallFailed:
            raise
        except Exception as error:
            raise ToolCallFailed(
                tool_error(server, tool, error)
                or ToolError(
                    code="unavailable",
                    message=f"the {server} server failed the call: {type(error).__name__}",
                    retryable=True,
                    tool=f"{server}/{tool}",
                )
            ) from None

    def list_tools(self, server: str) -> list[str]:
        held = self._held.get(principal_key(self.default))
        return held.gateway.list_tools(server) if held is not None else []

    async def start(self) -> None:
        await self.held(self.default)

    async def close(self) -> None:
        for held in list(self._held.values()):
            held.stop.set()
        for held in list(self._held.values()):
            try:
                await held.task
            except BaseException:  # a server that died while held; nothing left to close
                pass
        self._held.clear()


class ServiceGateway(Protocol):
    """What the service needs of a gateway: the graph's `ToolGateway` plus its lifecycle."""

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any: ...
    def list_tools(self, server: str) -> list[str]: ...
    def services_for(self, principal: Principal) -> dict[str, Any] | None: ...
    async def start(self) -> None: ...
    async def close(self) -> None: ...


@dataclass
class StaticGateway:
    """A fixed `ToolGateway` (the fake world of the tests, a recorded fixture) as a service
    gateway: one connection for every principal, nothing to open or close."""

    inner: Any

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any:
        return await self.inner.call(server, tool, arguments)

    def list_tools(self, server: str) -> list[str]:
        tools: list[str] = self.inner.list_tools(server)
        return tools

    def services_for(self, principal: Principal) -> dict[str, Any] | None:
        del principal
        return None

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None


@dataclass
class Wiring:
    """Everything the service and the command line run the graph with.

    `tools` replaces the MCP servers (tests use the fake world through `StaticGateway`).
    """

    settings: Settings
    transport: Transport = "in_process"
    worker: bool = True
    models: ModelFactory | None = None
    tools: ServiceGateway | None = None
    gateway: ServiceGateway = field(init=False)
    ledger: LedgerStore = field(init=False)
    checkpointer: BaseCheckpointSaver[Any] | None = field(init=False, default=None)
    _stack: AsyncExitStack | None = field(init=False, default=None)
    _worker: Any = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.settings = self.settings.ensure()
        self.models = self.models or ModelFactory(self.settings)
        self.gateway = self.tools or PrincipalGateway(self.settings, self.transport)
        self.ledger = open_ledger(self.settings)

    @cached_property
    def decisions(self) -> DecisionBook:
        """The service's own signed decisions, beside the queue; opened on first use."""
        from avk_agents.jobs.decisions import DecisionBook
        from avk_agents.jobs.queue import open_queue

        return DecisionBook(open_queue(self.settings), self.settings)

    async def __aenter__(self) -> Wiring:
        await self.start()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def start(self) -> None:
        if self._stack is not None:
            return
        from avk_agents.jobs.approvals import require_shared_key

        require_shared_key(self.settings)  # replicas must verify each other's approvals
        stack = AsyncExitStack()
        self.checkpointer = await stack.enter_async_context(checkpointer_for(self.settings))
        try:
            await self.gateway.start()
            if self.worker and "engine" not in self.settings.remote_mcp.urls:
                self._worker = self._start_worker()
        except BaseException:
            await self.gateway.close()
            await stack.aclose()
            raise
        self._stack = stack

    def _start_worker(self) -> Any:
        from avk_agents.catalog.duckdb_catalog import Catalog
        from avk_agents.catalog.stores import open_run_store
        from avk_agents.jobs.queue import open_queue
        from avk_agents.jobs.worker import EngineWorker
        from avk_agents.mcp_servers.valuation_engine.service import ValuationEngineService

        engine = ValuationEngineService(self.settings, self.settings.principal)
        store = open_run_store(self.settings)  # WP22: a bucket mirror when configured
        worker = EngineWorker(
            self.settings,
            queue=open_queue(self.settings),
            store=store,
            catalog=Catalog(store),
            engine=engine.engine,
            limits=engine.limits,
            specs=engine.spec_store,
            artefacts=engine.artefacts,
        )
        worker.start()
        return worker

    async def close(self) -> None:
        if self._worker is not None:
            self._worker.stop()
            self._worker = None
        await self.gateway.close()
        if self._stack is not None:
            await self._stack.aclose()
            self._stack = None
        self.ledger.close()

    def runtime(self, events: EventSink, **overrides: Any) -> AgentRuntime:
        """The graph's runtime: this wiring's gateway, ledger, models and settings."""
        assert self.models is not None
        fields: dict[str, Any] = {
            "gateway": self.gateway,
            "ledger": self.ledger,
            "models": self.models,
            "settings": self.settings,
            "events": events,
        }
        return AgentRuntime(**{**fields, **overrides})

    def server_info(self) -> tuple[ServerInfo, ...]:
        return tuple(
            ServerInfo(
                name=name,
                version=SERVER_VERSION,
                tools=tuple(self.gateway.list_tools(name)),
                transport=(
                    "http"
                    if isinstance(self.gateway, PrincipalGateway) and name in self.gateway.http_urls
                    else self.transport
                ),
            )
            for name in SERVERS
        )
