"""Principal-specific credential providers for remote MCP (plan sections 6.0, 12 and 15)."""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any, Protocol

import httpx
import jwt
from pydantic import SecretStr

from avk_agents.config import RemoteMCP
from avk_agents.mcp_servers.http import jwt_principal
from avk_agents.mcp_servers.scopes import TOOL_ACCESS
from avk_agents.schemas.tools import Principal

HttpClientFactory = Callable[..., httpx.AsyncClient]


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
        client_factory: HttpClientFactory = httpx.AsyncClient,
    ) -> None:
        self.config = config
        self.endpoint = endpoint
        self.path = path
        self.client_factory = client_factory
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
        scopes = {
            rule.scope
            for rule in TOOL_ACCESS[server].values()
            if rule.role is None or rule.role == principal.role
        }
        if principal.role == "viewer":
            scopes.discard("avk:compute")
        try:
            async with self.client_factory(timeout=httpx.Timeout(10)) as client:
                response = await client.post(
                    self.endpoint,
                    auth=(client_id, secret),
                    follow_redirects=False,
                    data={
                        "grant_type": "client_credentials",
                        "resource": resource,
                        "scope": " ".join(sorted(scopes)),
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


def token_provider(config: RemoteMCP, client_factory: HttpClientFactory) -> TokenProvider:
    if config.token_file and not config.token_endpoint and config.credentials_file is None:
        return TokenFileProvider(config, config.token_file)
    if config.token_file is None and config.token_endpoint and config.credentials_file is not None:
        return ClientCredentialsProvider(
            config, config.token_endpoint, config.credentials_file, client_factory
        )
    raise ValueError("configure an MCP token file or a token endpoint with client credentials")


class PrincipalAuth(httpx.Auth):
    """Add a fresh credential to each request on a principal's MCP connection."""

    def __init__(self, provider: TokenProvider, server: str, principal: Principal) -> None:
        self.provider = provider
        self.server = server
        self.principal = principal

    async def async_auth_flow(
        self, request: httpx.Request
    ) -> AsyncGenerator[httpx.Request, httpx.Response]:
        token = await self.provider.token(self.server, self.principal)
        request.headers["Authorization"] = f"Bearer {token.get_secret_value()}"
        yield request
