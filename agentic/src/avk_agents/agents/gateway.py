"""Tool gateway, the tool-result guard, and the fixture-replaying fake (plan sections 6, 8.3).

- `ToolGateway` is the transport: `call(server, tool, arguments)` returns the tool's structured
  result as JSON, or raises `ToolCallFailed` for a `ToolError` result.
- `FastMCPGateway` holds one `fastmcp.Client` per server, over an in-memory FastMCP instance (the
  service wiring) or a stdio command.
- `FakeGateway` replays canned, schema-valid results from JSON fixtures (`agents/fixtures`).
- `ToolResultGuard` wraps any gateway. Every call the graph makes passes through it: it enforces
  the per-question call budget, validates the result into its schema, stamps evidence items and
  passages into the ledger, emits `tool_call` and `tool_result` events, and prepares a truncated
  view for a language model in which every passage's text is fenced as data (R7).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from avk_agents.agents.facts import from_result, merge_facts
from avk_agents.agents.runtime import AgentRuntime, BudgetExhausted
from avk_agents.agents.tools import spec as tool_spec
from avk_agents.governance.redaction import REDACTED
from avk_agents.schemas.docs import Passage
from avk_agents.schemas.provenance import EvidenceItem, canonical_json
from avk_agents.schemas.tools import AttributionResult, ToolError

MODEL_VIEW_CHARS = 12_000
MODEL_VIEW_ITEMS = 50
# Job polls are bounded by the job's time limits (G-8), not by the question's call budget.
UNCOUNTED_TOOLS = frozenset({("valuation-engine", "wait_job"), ("valuation-engine", "get_job")})
SECRET_ARGUMENTS = frozenset({"approval_token"})


def loggable(arguments: Mapping[str, Any]) -> dict[str, Any]:
    """Tool arguments as the thread's events record them. An approval token is a bearer
    credential for compute, so it never enters the event log (plan section 15 R9)."""
    return {
        key: REDACTED if key in SECRET_ARGUMENTS and value else value
        for key, value in arguments.items()
    }


class ToolGateway(Protocol):
    """interfaces.md section 5."""

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any: ...
    def list_tools(self, server: str) -> list[str]: ...


class ToolCallFailed(Exception):
    """A tool returned a `ToolError` (or its result failed schema validation)."""

    def __init__(self, error: ToolError) -> None:
        super().__init__(f"{error.code}: {error.message}")
        self.error = error


def tool_error_of(result: Any) -> ToolError | None:
    """A `ToolError` result, recognised by its `error: true` marker."""
    if isinstance(result, Mapping) and result.get("error") is True and "code" in result:
        try:
            return ToolError.model_validate(dict(result))
        except ValidationError:
            return ToolError(code="internal", message=str(result.get("message", "tool error")))
    return None


def unwrap(structured: Any) -> Any:
    """FastMCP wraps non-object results (lists, unions) as `{"result": ...}`."""
    if isinstance(structured, Mapping) and set(structured) == {"result"}:
        return structured["result"]
    return structured


@dataclass(frozen=True)
class StdioServer:
    """A server spawned over stdio, e.g. `StdioServer("avk-data-mcp")`."""

    command: str
    args: tuple[str, ...] = ()
    env: dict[str, str] | None = None
    cwd: str | None = None


class FastMCPGateway:
    """One persistent `fastmcp.Client` per server (in-memory FastMCP or stdio command)."""

    def __init__(self, servers: Mapping[str, Any], *, timeout: float = 60.0) -> None:
        from fastmcp import Client
        from fastmcp.client.transports import StdioTransport

        self._clients: dict[str, Any] = {}
        for name, target in servers.items():
            if isinstance(target, Client):
                self._clients[name] = target
            elif isinstance(target, StdioServer):
                transport = StdioTransport(
                    command=target.command,
                    args=list(target.args),
                    env=target.env,
                    cwd=target.cwd,
                )
                self._clients[name] = Client(transport, timeout=timeout)
            else:  # a FastMCP server instance: in-memory transport
                self._clients[name] = Client(target, timeout=timeout)
        self._tools: dict[str, list[str]] = {}
        self._stack: AsyncExitStack | None = None

    async def __aenter__(self) -> FastMCPGateway:
        await self.connect()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def connect(self) -> None:
        if self._stack is not None:
            return
        stack = AsyncExitStack()
        for name, client in self._clients.items():
            await stack.enter_async_context(client)
            self._tools[name] = sorted(tool.name for tool in await client.list_tools())
        self._stack = stack

    async def close(self) -> None:
        if self._stack is not None:
            await self._stack.aclose()
            self._stack = None

    def connected(self) -> bool:
        """Whether every client is still connected: a remote server's restart or a dropped
        network ends a Streamable HTTP connection (WP19, plan section 12)."""
        return self._stack is not None and all(c.is_connected() for c in self._clients.values())

    def list_tools(self, server: str) -> list[str]:
        return list(self._tools.get(server, ()))

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any:
        if self._stack is None:
            await self.connect()
        client = self._clients.get(server)
        if client is None:
            raise ToolCallFailed(ToolError(code="unavailable", message=f"no server {server}"))
        result = await client.call_tool(tool, arguments, raise_on_error=False)
        if result.is_error:
            text = " ".join(getattr(part, "text", "") for part in result.content).strip()
            raise ToolCallFailed(
                ToolError(code="internal", message=text or "tool failed", tool=f"{server}/{tool}")
            )
        data = unwrap(result.structured_content)
        if (error := tool_error_of(data)) is not None:
            raise ToolCallFailed(error)
        return data


def call_key(server: str, tool: str, arguments: Mapping[str, Any]) -> str:
    return canonical_json({"server": server, "tool": tool, "arguments": dict(arguments)}).decode()


@dataclass
class FixtureCall:
    server: str
    tool: str
    arguments: dict[str, Any]
    responses: list[Any]  # results in order; `{"tool_error": {...}}` raises ToolCallFailed


def fixture_path(name: str) -> Path:
    return Path(str(files("avk_agents.agents.fixtures").joinpath(f"{name}.json")))


def fixture_names() -> list[str]:
    folder = Path(str(files("avk_agents.agents.fixtures")))
    return sorted(path.stem for path in folder.glob("*.json"))


class FakeGateway:
    """Replays recorded tool results (the walkthrough fixtures) without any server.

    Calls are matched on server, tool and canonical arguments. A key recorded with several
    responses returns them in order and then repeats the last one (a job polled until it
    completes). `fail` injects failures ahead of the fixtures, and `crash_on` raises an
    exception that is not a tool error, which tests use to simulate a process crash.
    """

    def __init__(self, calls: Iterable[FixtureCall] = (), *, name: str = "custom") -> None:
        self.name = name
        self._responses: dict[str, list[Any]] = {}
        self._tools: dict[str, set[str]] = {}
        for call in calls:
            key = call_key(call.server, call.tool, call.arguments)
            self._responses.setdefault(key, []).extend(call.responses)
            self._tools.setdefault(call.server, set()).add(call.tool)
        self._served: dict[str, int] = {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.missing: list[tuple[str, str, dict[str, Any]]] = []
        self.fail: dict[tuple[str, str], list[ToolError]] = {}
        self.crash_on: dict[tuple[str, str], int] = {}  # tool -> call number that crashes

    @classmethod
    def from_fixture(cls, *names: str) -> FakeGateway:
        calls: list[FixtureCall] = []
        for name in names:
            calls.extend(load_fixture(name))
        return cls(calls, name="+".join(names))

    def list_tools(self, server: str) -> list[str]:
        return sorted(self._tools.get(server, set()))

    def count(self, tool: str, server: str | None = None) -> int:
        return sum(1 for s, t, _ in self.calls if t == tool and (server is None or s == server))

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any:
        self.calls.append((server, tool, dict(arguments)))
        number = self.count(tool, server)
        if self.crash_on.get((server, tool)) == number:
            raise SimulatedCrash(f"{server}/{tool} call {number}")
        injected = self.fail.get((server, tool))
        if injected:
            raise ToolCallFailed(injected.pop(0))
        key = call_key(server, tool, arguments)
        responses = self._responses.get(key)
        if not responses:
            self.missing.append((server, tool, dict(arguments)))
            raise ToolCallFailed(
                ToolError(
                    code="not_found",
                    message=f"no fixture for {server}/{tool}",
                    tool=f"{server}/{tool}",
                )
            )
        index = self._served.get(key, 0)
        self._served[key] = index + 1
        response = responses[min(index, len(responses) - 1)]
        if isinstance(response, Mapping) and "tool_error" in response:
            raise ToolCallFailed(ToolError.model_validate(response["tool_error"]))
        if (error := tool_error_of(response)) is not None:
            raise ToolCallFailed(error)
        return json.loads(json.dumps(response))


class SimulatedCrash(RuntimeError):
    """Raised by `FakeGateway.crash_on`: the process 'dies' in the middle of a node."""


def load_fixture(name: str) -> list[FixtureCall]:
    document = json.loads(fixture_path(name).read_text("utf-8"))
    return [
        FixtureCall(
            server=entry["server"],
            tool=entry["tool"],
            arguments=entry["arguments"],
            responses=entry["responses"],
        )
        for entry in document["calls"]
    ]


def fixture_meta(name: str) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(fixture_path(name).read_text("utf-8"))
    return {key: value for key, value in document.items() if key != "calls"}


# The guard ---------------------------------------------------------------------------------

_FENCE_CLOSE = re.compile(r"</\s*data\s*>", re.IGNORECASE)


def fence_passage(passage: Passage) -> str:
    """A passage's text as data for a model (R7): it can never close its own fence."""
    text = _FENCE_CLOSE.sub("</ data>", passage.text)
    return (
        f'<data kind="passage" passage_id="{passage.passage_id}" path="{passage.path}" '
        f'anchor="{passage.anchor}">\n{text}\n</data>'
    )


def walk(value: Any) -> Iterator[Any]:
    """Every object inside a validated result (models, lists, tuples and mappings)."""
    yield value
    if isinstance(value, BaseModel):
        for name in type(value).model_fields:
            yield from walk(getattr(value, name))
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from walk(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from walk(item)


def evidence_in(value: Any) -> list[EvidenceItem]:
    seen: dict[str, EvidenceItem] = {}
    for item in walk(value):
        if isinstance(item, EvidenceItem):
            seen.setdefault(item.evidence_id, item)
    return list(seen.values())


def passages_in(value: Any) -> list[Passage]:
    seen: dict[str, Passage] = {}
    for item in walk(value):
        if isinstance(item, Passage):
            seen.setdefault(item.passage_id, item)
    return list(seen.values())


def _model_json(value: Any) -> Any:
    """JSON for a model: passages fenced, long lists cut, vectors summarised."""
    if isinstance(value, Passage):
        return {
            "passage_id": value.passage_id,
            "heading": value.heading,
            "text": fence_passage(value),
        }
    if isinstance(value, EvidenceItem):
        body = value.model_dump(mode="json", exclude={"provenance"})
        body["provenance"] = {
            "run_ids": list(value.provenance.run_ids),
            "tool": value.provenance.tool,
            "function": value.provenance.function,
        }
        if value.vector is not None and len(value.vector) > 12:
            body["vector"] = f"[{len(value.vector)} values; use run_analytic, not arithmetic]"
        return body
    if isinstance(value, BaseModel):
        return {name: _model_json(getattr(value, name)) for name in type(value).model_fields}
    if isinstance(value, Mapping):
        return {str(key): _model_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        head = [_model_json(item) for item in value[:MODEL_VIEW_ITEMS]]
        if len(value) > MODEL_VIEW_ITEMS:
            head.append(f"[{len(value) - MODEL_VIEW_ITEMS} more items not shown]")
        return head
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def model_view(value: Any, *, limit: int = MODEL_VIEW_CHARS) -> str:
    """The text a language model sees for a tool result (truncated, passages fenced)."""
    text = json.dumps(_model_json(value), ensure_ascii=False, default=str)
    if len(text) > limit:
        return text[:limit] + f"... [truncated: {len(text) - limit} more characters]"
    return text


@dataclass
class ToolContext:
    """Who is calling: the thread, the task and the node (for the ledger and the events)."""

    thread_id: str
    node: str
    task_id: str | None = None
    retries_used: int = 0
    calls: int = 0
    evidence: dict[str, EvidenceItem] = field(default_factory=dict)
    passages: dict[str, Passage] = field(default_factory=dict)
    facts: dict[str, Any] = field(default_factory=dict)  # audit facts (agents/facts.py)
    origins: dict[str, dict[str, Any]] = field(default_factory=dict)  # id -> producing call


class ToolResultGuard:
    """The single path from the graph to a tool (plan 8.3, tool-result guard)."""

    def __init__(self, runtime: AgentRuntime) -> None:
        self.runtime = runtime

    async def call(
        self,
        ctx: ToolContext,
        server: str,
        tool: str,
        arguments: Mapping[str, Any] | None = None,
        *,
        retries: int | None = None,
        counted: bool = True,
    ) -> Any:
        """Call a tool and return its validated result, retrying retryable errors.

        `retries` caps the retries for this call; a task never uses more than
        `Budget.max_retries_per_task` across its calls. `counted=False` leaves the call out
        of the question's tool-call budget: the approval gate's issuance and token-bearing
        resubmission, which a human decision on a card bounds (plan 8.4, like job polls).
        """
        budget = self.runtime.budget
        allowed = budget.max_retries_per_task if retries is None else retries
        args = _jsonable(dict(arguments or {}))
        while True:
            try:
                return await self._once(ctx, server, tool, args, counted=counted)
            except ToolCallFailed as failed:
                retry = (
                    failed.error.retryable
                    and ctx.retries_used < budget.max_retries_per_task
                    and allowed > 0
                )
                if not retry:
                    raise
                ctx.retries_used += 1
                allowed -= 1

    async def _once(
        self,
        ctx: ToolContext,
        server: str,
        tool: str,
        arguments: dict[str, Any],
        *,
        counted: bool = True,
    ) -> Any:
        runtime = self.runtime
        if counted and (server, tool) not in UNCOUNTED_TOOLS:
            try:
                runtime.budget.take_call(ctx.thread_id)
            except BudgetExhausted:
                runtime.log.emit(
                    ctx.thread_id,
                    "error",
                    f"tool-call budget exhausted before {server}/{tool}",
                    node=ctx.node,
                    payload={"task_id": ctx.task_id, "budget": "tool-call"},
                )
                raise
            ctx.calls += 1
        runtime.log.emit(
            ctx.thread_id,
            "tool_call",
            f"{server}/{tool}",
            node=ctx.node,
            payload={
                "task_id": ctx.task_id,
                "server": server,
                "tool": tool,
                "arguments": loggable(arguments),
            },
        )
        try:
            raw = await runtime.gateway.call(server, tool, arguments)
            if (error := tool_error_of(raw)) is not None:
                raise ToolCallFailed(error)
            value = validate(server, tool, raw)
            if (
                isinstance(value, AttributionResult)
                and value.suppressed is not None
                and (value.suppressed_policies or 0) < arguments.get("min_cell", 10)
            ):
                raise ToolCallFailed(
                    ToolError(code="guardrail", message="Attribution is unavailable")
                )
        except ToolCallFailed as failed:
            runtime.log.emit(
                ctx.thread_id,
                "tool_result",
                f"{server}/{tool} failed: {failed.error.code}",
                node=ctx.node,
                payload={
                    "task_id": ctx.task_id,
                    "server": server,
                    "tool": tool,
                    "ok": False,
                    "error": failed.error.model_dump(mode="json"),
                },
            )
            raise
        items = evidence_in(value)
        passages = passages_in(value)
        self._stamp(ctx, items, passages)
        ctx.facts = merge_facts(ctx.facts, from_result(tool, arguments, value))
        for item in items:
            ctx.origins.setdefault(
                item.evidence_id, {"server": server, "tool": tool, "arguments": arguments}
            )
        runtime.log.emit(
            ctx.thread_id,
            "tool_result",
            f"{server}/{tool}",
            node=ctx.node,
            payload={
                "task_id": ctx.task_id,
                "server": server,
                "tool": tool,
                "ok": True,
                "evidence_ids": [item.evidence_id for item in items],
                "passage_ids": [passage.passage_id for passage in passages],
            },
        )
        return value

    def _stamp(
        self, ctx: ToolContext, items: Sequence[EvidenceItem], passages: Sequence[Passage]
    ) -> None:
        ledger = self.runtime.ledger
        new_items = [
            item
            for item in items
            if item.evidence_id not in ctx.evidence
            and ledger.get(ctx.thread_id, item.evidence_id) is None
        ]
        if new_items:
            ledger.record(ctx.thread_id, new_items, node=ctx.node)
            self.runtime.log.emit(
                ctx.thread_id,
                "evidence",
                "evidence recorded",
                node=ctx.node,
                payload={
                    "task_id": ctx.task_id,
                    "evidence_ids": [item.evidence_id for item in new_items],
                },
            )
        for item in items:
            ctx.evidence.setdefault(item.evidence_id, item)
        known = ledger.passages(ctx.thread_id)
        new_passages = [
            passage
            for passage in passages
            if passage.passage_id not in ctx.passages and passage.passage_id not in known
        ]
        if new_passages:
            ledger.record_passages(ctx.thread_id, new_passages)
        for passage in passages:
            ctx.passages.setdefault(passage.passage_id, passage)


def validate(server: str, tool: str, raw: Any) -> Any:
    """Validate a raw result into the tool's schema (ToolCallFailed when it does not fit)."""
    known = tool_spec(server, tool)
    if known is None or known.result is None:
        return raw
    try:
        return known.result.validate_python(raw)
    except ValidationError as exc:
        raise ToolCallFailed(
            ToolError(
                code="internal",
                message=f"{server}/{tool} result failed schema validation: "
                f"{exc.error_count()} error(s)",
                tool=f"{server}/{tool}",
            )
        ) from exc


def _jsonable(value: Any) -> Any:
    """Arguments as JSON types (models dumped), so fixtures and MCP see the same payload."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", exclude_defaults=False)
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value
