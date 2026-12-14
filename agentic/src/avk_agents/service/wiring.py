"""Service wiring: servers, gateway, ledger, verifier, models and checkpointer (WP8).

Plan sections 4, 6, 8.3 and 12; interfaces.md sections 4 to 7. `Wiring` builds, for the agent
service and the command line:

- the three MCP servers, in process (FastMCP instances over in-memory clients) or as stdio
  commands (`avk-data-mcp`, `avk-engine-mcp`, `avk-docs-mcp`, resolved beside the interpreter);
- `PrincipalGateway`, the graph's `ToolGateway`: one `FastMCPGateway` per principal, because
  the servers filter by their principal (entitlements, G-9) and approvals bind to it (5.2).
  Calls run as the thread's requester; `valuation-engine/issue_approval` runs as the person who
  decided the approval card, so a reviewer's approval is issued by a reviewer principal;
- a `DuckDBLedger` at `Settings.ledger_db` (append-only, hash-chained);
- the `ModelFactory` (offline deterministic mode unless a provider is configured);
- the engine worker (one thread, one run at a time under `Settings.engine_lock`);
- the `AsyncSqliteSaver` checkpointer at `Settings.checkpoints_db`.

The verifier is the graph's default `GatewayVerifier` over the same gateway, so A3 and A4
re-read and recompute through the servers as the thread's requester.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from contextlib import AsyncExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import httpx
from langgraph.checkpoint.base import BaseCheckpointSaver

from avk_agents.agents.checkpoint import sqlite_checkpointer
from avk_agents.agents.gateway import FastMCPGateway, StdioServer, ToolCallFailed
from avk_agents.agents.models import ModelFactory
from avk_agents.agents.runtime import AgentRuntime, EventSink
from avk_agents.agents.tools import DATA, DOCS, ENGINE
from avk_agents.config import Settings
from avk_agents.governance.ledger_store import DuckDBLedger
from avk_agents.mcp_servers import SERVER_ENTRY_POINTS, entry_point
from avk_agents.schemas.provenance import canonical_json
from avk_agents.schemas.service import ServerInfo
from avk_agents.schemas.tools import Principal, ToolError

from .mcp_tokens import HttpClientFactory, PrincipalAuth, TokenProvider, token_provider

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
        http_client_factory: HttpClientFactory = httpx.AsyncClient,
    ) -> None:
        self.settings = settings
        self.transport = transport
        self.default = default or settings.principal
        self.timeout = timeout
        self.http_client_factory = http_client_factory
        self.http_urls = {
            name: settings.remote_mcp.urls[key]
            for name, key in HTTP_KEYS.items()
            if key in settings.remote_mcp.urls
        }
        if transport == "http" and len(self.http_urls) != len(SERVERS):
            raise ValueError("explicit HTTP transport requires URLs for all three MCP servers")
        self.tokens: TokenProvider | None = (
            token_provider(settings.remote_mcp, http_client_factory) if self.http_urls else None
        )
        self._held: dict[tuple[str, str | None], _Held] = {}
        self._opening: dict[tuple[str, str | None], asyncio.Future[_Held]] = {}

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

    async def _open(self, principal: Principal, selected: str | None) -> _Held:
        names = (selected,) if selected is not None else SERVERS
        local: InProcessServers | None = None
        targets: dict[str, Any] = {}
        local_names = set(names) - self.http_urls.keys()
        if local_names:
            if self.transport == "stdio":
                stdio = stdio_servers(self.settings, principal)
                targets.update((name, stdio[name]) for name in names if name in local_names)
            else:
                local = in_process_servers(self.settings, principal)
                for name in set(SERVERS) - local_names:
                    local.services.pop(name)
                    local.servers.pop(name)
                targets.update(local.servers)
        if self.tokens is not None:
            from fastmcp import Client
            from fastmcp.client.transports import StreamableHttpTransport

            for name in names:
                url = self.http_urls.get(name)
                if url is None:
                    continue
                targets[name] = Client(
                    StreamableHttpTransport(
                        url,
                        auth=PrincipalAuth(self.tokens, HTTP_KEYS[name], principal),
                        httpx_client_factory=self._mcp_http_client,
                    ),
                    timeout=self.timeout,
                )
        gateway = FastMCPGateway(targets, timeout=self.timeout)
        ready: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        stop = asyncio.Event()
        task = asyncio.create_task(
            self._hold(gateway, ready, stop), name=f"mcp-{principal.user_id}"
        )
        try:
            await ready
        except asyncio.CancelledError:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise
        except BaseException:
            await asyncio.gather(task, return_exceptions=True)
            raise
        return _Held(gateway=gateway, task=task, stop=stop, local=local)

    def _mcp_http_client(
        self,
        headers: dict[str, str] | None = None,
        timeout: httpx.Timeout | None = None,
        auth: httpx.Auth | None = None,
        **_: Any,
    ) -> httpx.AsyncClient:
        return self.http_client_factory(
            headers=headers,
            timeout=timeout or httpx.Timeout(30, read=self.timeout),
            auth=auth,
            follow_redirects=False,
        )

    async def held(self, principal: Principal, selected: str | None = None) -> _Held:
        key = (principal_key(principal), selected)
        if key in self._held:
            return self._held[key]
        pending = self._opening.get(key)
        if pending is None:
            pending = asyncio.get_running_loop().create_future()
            self._opening[key] = pending
            try:
                held = await self._open(principal, selected)
            except BaseException as error:
                pending.set_exception(error)
                pending.exception()
                del self._opening[key]
                raise
            self._held[key] = held
            pending.set_result(held)
            del self._opening[key]
            return held
        return await asyncio.shield(pending)

    async def gateway_for(
        self, principal: Principal, selected: str | None = None
    ) -> FastMCPGateway:
        return (await self.held(principal, selected)).gateway

    def services_for(self, principal: Principal) -> dict[str, Any] | None:
        """The in-process services of an opened principal (None over stdio)."""
        held = self._held.get((principal_key(principal), None))
        return held.local.services if held is not None and held.local is not None else None

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any:
        principal = self.principal_for(server, tool)
        # Start up the default gateway to advertise all tools. Open each other principal's
        # HTTP deployment on demand so an engine reviewer needs only engine credentials.
        selected = server if self.http_urls and principal != self.default else None
        try:
            gateway = await self.gateway_for(principal, selected)
        except Exception as error:
            raise ToolCallFailed(
                ToolError(
                    code="unavailable",
                    message=f"the {server} server could not be reached: {type(error).__name__}",
                    retryable=True,
                    tool=f"{server}/{tool}",
                )
            ) from None
        try:
            return await gateway.call(server, tool, arguments)
        except ToolCallFailed:
            raise
        except Exception:
            if server not in self.http_urls:
                raise
            raise ToolCallFailed(
                ToolError(
                    code="unavailable",
                    message=f"the {server} HTTP tool call failed",
                    tool=f"{server}/{tool}",
                    retryable=True,
                )
            ) from None

    def list_tools(self, server: str) -> list[str]:
        held = self._held.get((principal_key(self.default), None))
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
    http_client_factory: HttpClientFactory = httpx.AsyncClient
    gateway: ServiceGateway = field(init=False)
    ledger: DuckDBLedger = field(init=False)
    checkpointer: BaseCheckpointSaver[Any] | None = field(init=False, default=None)
    _stack: AsyncExitStack | None = field(init=False, default=None)
    _worker: Any = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.settings = self.settings.ensure()
        self.models = self.models or ModelFactory(self.settings)
        self.gateway = self.tools or PrincipalGateway(
            self.settings, self.transport, http_client_factory=self.http_client_factory
        )
        self.ledger = DuckDBLedger(self.settings.ledger_db)

    async def __aenter__(self) -> Wiring:
        await self.start()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def start(self) -> None:
        if self._stack is not None:
            return
        stack = AsyncExitStack()
        self.checkpointer = await stack.enter_async_context(
            sqlite_checkpointer(self.settings.checkpoints_db)
        )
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
        from avk_agents.catalog.run_store import RunStore
        from avk_agents.jobs.queue import JobQueue
        from avk_agents.jobs.worker import EngineWorker
        from avk_agents.mcp_servers.valuation_engine.service import ValuationEngineService

        engine = ValuationEngineService(self.settings, self.settings.principal)
        store = RunStore(self.settings.runstore)
        worker = EngineWorker(
            self.settings,
            queue=JobQueue(self.settings.jobs_db),
            store=store,
            catalog=Catalog(store),
            engine=engine.engine,
            limits=engine.limits,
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
                    if self.tools is None and HTTP_KEYS[name] in self.settings.remote_mcp.urls
                    else self.transport
                ),
            )
            for name in SERVERS
        )
