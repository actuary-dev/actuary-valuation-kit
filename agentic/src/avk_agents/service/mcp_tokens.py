"""The agent side of the remote tool servers: tokens per principal (plan sections 6.0, 12, 15).

- `TokenProvider`s supply a bearer for one principal on one server: `ClientCredentialsProvider`
  (the client-credentials grant against `AVK_AGENTS_MCP_TOKEN_ENDPOINT`, one provisioned client
  per subject) or `TokenFileProvider` (a development token file). Either checks that the token
  it hands out names the principal it is for and grants no more than that principal holds, so a
  misfiled credential is never forwarded under another person's name.
- `PrincipalAuth` adds a fresh bearer to every request of a principal's MCP connection.
- `RefusalsAsErrors` turns a 401 or 403 from a resource server into a JSON-RPC error for that one
  request. The MCP client would otherwise end the whole connection on any HTTP error status, and
  every later call for the principal would fail; `tool_error` maps the error to a `ToolError`.

Tokens travel only as `SecretStr` and in the `Authorization` header. No message, log line or
`ToolError` here carries one; credentials appear only as set or not set.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any, Protocol

import httpx
import jwt
from mcp.shared.exceptions import McpError
from pydantic import SecretStr

from avk_agents.config import RemoteMCP
from avk_agents.mcp_servers.http import jwt_principal
from avk_agents.mcp_servers.scopes import granted_scopes
from avk_agents.schemas.tools import Principal, ToolError

TransportFactory = Callable[[], httpx.AsyncBaseTransport]

# JSON-RPC implementation-defined server errors (-32000 to -32099) for refused requests.
UNAUTHORIZED = -32001  # 401: no credential, or the server rejected it
FORBIDDEN = -32003  # 403 insufficient_scope
_NO_CREDENTIAL = "avk_no_credential"  # request extension: the provider had no token
_SCOPE = re.compile(r'scope="([^"]*)"')


def default_transport() -> httpx.AsyncBaseTransport:
    return httpx.AsyncHTTPTransport()


class TokenUnavailable(RuntimeError):
    """A generic failure that can safely be emitted without credential material."""


class TokenProvider(Protocol):
    async def token(self, server: str, principal: Principal) -> SecretStr: ...


def _matches(
    value: object, config: RemoteMCP, server: str, expected: Principal
) -> tuple[SecretStr, float]:
    """Check credential routing locally. The MCP server verifies the signature."""
    try:
        if not isinstance(value, str):
            raise ValueError
        claims = jwt.decode(value, options={"verify_signature": False})
        caller = jwt_principal(claims, config)
        if caller.user_id != expected.user_id or caller.role != expected.role:
            raise ValueError
        for given, allowed in (
            (caller.products, expected.products),
            (caller.legal_entities, expected.legal_entities),
        ):
            if allowed is not None and (given is None or not set(given).issubset(allowed)):
                raise ValueError
        audience = config.audiences.get(server)
        actual = claims.get("aud")
        if (
            audience
            and audience != actual
            and (not isinstance(actual, list) or audience not in actual)
        ):
            raise ValueError
        if config.issuer and config.issuer != claims.get("iss"):
            raise ValueError
        expires = float(claims["exp"])
        if not time.time() < expires < float("inf"):
            raise ValueError
    except (jwt.PyJWTError, KeyError, TypeError, ValueError, OverflowError):
        raise TokenUnavailable("remote MCP credential is unavailable for this principal") from None
    return SecretStr(value), expires


def _user_record(path: Path, principal: Principal) -> dict[str, Any]:
    try:
        records = json.loads(path.read_text(encoding="utf-8"))
        record = records[principal.user_id]
        if isinstance(record, dict):
            return record
    except (OSError, KeyError, ValueError, TypeError):
        pass
    raise TokenUnavailable("remote MCP credential is unavailable for this principal")


class TokenFileProvider:
    """Read a fresh token on every use so a development token file can be rotated."""

    def __init__(self, config: RemoteMCP, path: Path) -> None:
        if os.environ.get("AVK_AGENTS_ENV", "dev") != "dev":
            raise ValueError("the MCP token file is development only")
        self.config = config
        self.path = path

    async def token(self, server: str, principal: Principal) -> SecretStr:
        record = await asyncio.to_thread(_user_record, self.path, principal)
        return _matches(record.get(server), self.config, server, principal)[0]


class ClientCredentialsProvider:
    """Use a provisioned OAuth client for each subject, refreshing per resource."""

    def __init__(
        self,
        config: RemoteMCP,
        endpoint: str,
        path: Path,
        transport: TransportFactory = default_transport,
    ) -> None:
        self.config = config
        self.endpoint = endpoint
        self.path = path
        self.transport = transport
        self.cache: dict[tuple[str, Principal], tuple[SecretStr, float]] = {}
        self.lock = asyncio.Lock()

    async def token(self, server: str, principal: Principal) -> SecretStr:
        key = (server, principal)
        async with self.lock:
            cached = self.cache.get(key)
            if cached is not None and cached[1] - time.time() > 15:
                return cached[0]
            result = await self._fetch(server, principal)
            self.cache[key] = result
            return result[0]

    async def _fetch(self, server: str, principal: Principal) -> tuple[SecretStr, float]:
        record = await asyncio.to_thread(_user_record, self.path, principal)
        client_id, secret = record.get("client_id"), record.get("client_secret")
        if not isinstance(client_id, str) or not isinstance(secret, str):
            raise TokenUnavailable("remote MCP client credentials are incomplete")
        resource = self.config.resources.get(server) or self.config.urls[server]
        try:
            async with httpx.AsyncClient(
                transport=self.transport(), timeout=httpx.Timeout(10)
            ) as client:
                response = await client.post(
                    self.endpoint,
                    auth=(client_id, secret),
                    follow_redirects=False,
                    data={
                        "grant_type": "client_credentials",
                        "resource": resource,
                        "scope": " ".join(granted_scopes(principal.role, server)),
                    },
                )
                response.raise_for_status()
                issued = response.json()
                if not isinstance(issued, dict) or (
                    str(issued.get("token_type")).lower() != "bearer"
                ):
                    raise ValueError
        except (httpx.HTTPError, ValueError, TypeError):
            raise TokenUnavailable("remote MCP token endpoint did not issue a credential") from None
        return _matches(issued.get("access_token"), self.config, server, principal)


def token_provider(config: RemoteMCP, transport: TransportFactory) -> TokenProvider:
    if config.token_file and not config.token_endpoint and config.credentials_file is None:
        return TokenFileProvider(config, config.token_file)
    if config.token_file is None and config.token_endpoint and config.credentials_file is not None:
        return ClientCredentialsProvider(
            config, config.token_endpoint, config.credentials_file, transport
        )
    raise ValueError("configure an MCP token file or a token endpoint with client credentials")


class PrincipalAuth(httpx.Auth):
    """Add a fresh credential to each request on a principal's MCP connection. Without one,
    the request is marked and never sent (`RefusalsAsErrors` answers it)."""

    def __init__(self, provider: TokenProvider, server: str, principal: Principal) -> None:
        self.provider = provider
        self.server = server
        self.principal = principal

    async def async_auth_flow(
        self, request: httpx.Request
    ) -> AsyncGenerator[httpx.Request, httpx.Response]:
        try:
            token = await self.provider.token(self.server, self.principal)
        except TokenUnavailable:
            request.extensions[_NO_CREDENTIAL] = True
        else:
            request.headers["Authorization"] = f"Bearer {token.get_secret_value()}"
        yield request


class RefusalsAsErrors(httpx.AsyncBaseTransport):
    """Answer a refused MCP request with a JSON-RPC error for that request id."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self.inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.extensions.get(_NO_CREDENTIAL):
            return self._error(request, UNAUTHORIZED, "no_credential", None)
        response = await self.inner.handle_async_request(request)
        if request.method != "POST" or response.status_code not in (401, 403):
            return response
        await response.aread()
        await response.aclose()
        challenge = _SCOPE.search(response.headers.get("www-authenticate", ""))
        if response.status_code == 403:
            scope = challenge.group(1) if challenge else None
            return self._error(request, FORBIDDEN, "insufficient_scope", scope)
        return self._error(request, UNAUTHORIZED, "invalid_token", None)

    @staticmethod
    def _error(
        request: httpx.Request, code: int, message: str, scope: str | None
    ) -> httpx.Response:
        try:
            sent = json.loads(request.content)
        except (ValueError, httpx.RequestNotRead):
            sent = None
        request_id = sent.get("id") if isinstance(sent, dict) else None
        if request_id is None:  # a notification: nothing waits for an answer
            return httpx.Response(202, request=request)
        error: dict[str, Any] = {"code": code, "message": message}
        if scope is not None:
            error["data"] = {"scope": scope}
        return httpx.Response(
            200, json={"jsonrpc": "2.0", "id": request_id, "error": error}, request=request
        )

    async def aclose(self) -> None:
        await self.inner.aclose()


def mcp_client_factory(transport: TransportFactory, read_timeout: float) -> Callable[..., Any]:
    """The `httpx_client_factory` of a principal's Streamable HTTP connection."""

    def create(
        headers: dict[str, str] | None = None,
        timeout: httpx.Timeout | None = None,
        auth: httpx.Auth | None = None,
        **_: Any,
    ) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            headers=headers,
            timeout=timeout or httpx.Timeout(30, read=read_timeout),
            auth=auth,
            follow_redirects=False,
            transport=RefusalsAsErrors(transport()),
        )

    return create


def _refusal(error: BaseException | None) -> McpError | None:
    """The `McpError` inside an exception, its causes or its group, if there is one."""
    seen: set[int] = set()
    pending = [error]
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, McpError):
            return current
        if isinstance(current, BaseExceptionGroup):
            pending.extend(current.exceptions)
        pending.extend((current.__cause__, current.__context__))
    return None


def tool_error(server: str, tool: str, raised: BaseException) -> ToolError | None:
    """The `ToolError` for a refusal answered by `RefusalsAsErrors`, else None."""
    error = _refusal(raised)
    if error is None:
        return None
    code, message = error.error.code, error.error.message
    name = f"{server}/{tool}"
    if code == FORBIDDEN:
        data = error.error.data
        scope = data.get("scope") if isinstance(data, dict) else None
        needs = f" needs the {scope} scope" if isinstance(scope, str) and scope else " is refused"
        return ToolError(
            code="not_entitled",
            message=f"{name}{needs} for this principal (403 insufficient_scope)",
            tool=name,
        )
    if code == UNAUTHORIZED and message == "no_credential":
        return ToolError(
            code="not_entitled",
            message="no credential is configured for this principal",
            tool=name,
        )
    if code == UNAUTHORIZED:
        return ToolError(
            code="unavailable",
            message=f"the {server} server refused this principal's credential (401)",
            retryable=True,
            tool=name,
        )
    return None
