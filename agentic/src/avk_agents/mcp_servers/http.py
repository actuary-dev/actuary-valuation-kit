"""Streamable HTTP with OAuth 2.1 resource-server checks for the three MCP servers.

Plan sections 6.0 (every request carries the user's identity and entitlements, and each server
applies them), 12 (Streamable HTTP, one deployment per server) and 15 (R7, R8, R9).

- `BearerVerifier` checks an RS256 bearer JWT on every request: signature against a JWKS URL or
  a local JWKS file, issuer, the server's audience, and expiry (which must be present).
- `ResourceAuth` answers a missing or invalid token with 401 and a `WWW-Authenticate: Bearer`
  challenge naming the protected-resource metadata (RFC 9728, as the MCP authorization
  specification requires), and a `tools/call` without the scope of `scopes.TOOL_ACCESS` with 403
  `insufficient_scope`. It strips the bearer before FastMCP sees the request.
- `scoped_tools` binds each tool to a service built for the request's principal (cached per
  principal), so one request can never read through another principal's service.
"""

from __future__ import annotations

import argparse
import logging
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from functools import lru_cache, wraps
from inspect import iscoroutinefunction, signature
from pathlib import Path
from typing import Any, cast, get_type_hints
from urllib.parse import urlsplit

import jwt
import uvicorn
from cryptography.hazmat.primitives import serialization
from fastmcp import FastMCP
from fastmcp.server.auth.providers.jwt import JWTVerifier
from fastmcp.server.dependencies import get_http_request
from fastmcp.server.http import StarletteWithLifespan
from mcp.types import ToolAnnotations
from pydantic import TypeAdapter
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from avk_agents.config import RemoteMCP, Settings
from avk_agents.schemas.tools import Principal

from .scopes import TOOL_ACCESS, Access, server_scopes

METADATA = "/.well-known/oauth-protected-resource"
HEALTH = "/health"
# Distinct defaults, so the three servers and the development issuer (8774) share one host.
DEFAULT_PORTS = {"data": 8771, "engine": 8772, "docs": 8773}


def jwt_principal(claims: Mapping[str, Any], config: RemoteMCP) -> Principal:
    """Map signed claims to a principal. A missing entitlement never grants access."""

    def entitlement(name: str) -> tuple[str, ...] | None:
        value = claims[name]
        if value is None:
            return None  # An explicit issuer grant for all values.
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ValueError("invalid entitlement claim")
        return tuple(value)

    return Principal.model_validate(
        {
            "user_id": claims["sub"],
            "role": claims[config.role_claim],
            "products": entitlement(config.products_claim),
            "legal_entities": entitlement(config.legal_entities_claim),
        },
        strict=True,
    )


def _quiet_verifier(**kwargs: Any) -> JWTVerifier:
    verifier = JWTVerifier(algorithm="RS256", **kwargs)
    # The library's debug messages can include token-derived values such as an untrusted kid.
    verifier.logger = logging.Logger(__name__)
    verifier.logger.disabled = True
    return verifier


class BearerVerifier:
    """Verify RS256 against a configured remote JWKS or a local set of public keys."""

    def __init__(self, config: RemoteMCP, server: str) -> None:
        audience = config.audiences.get(server)
        if not config.issuer or not config.jwks or not audience:
            raise ValueError("HTTP MCP requires an auth issuer, JWKS and server audience")
        self.config = config
        self.remote: JWTVerifier | None = None
        self.local: dict[str | None, JWTVerifier] = {}
        if config.jwks.startswith(("https://", "http://")):
            self.remote = _quiet_verifier(
                jwks_uri=config.jwks, issuer=config.issuer, audience=audience
            )
        else:
            data = Path(config.jwks).read_text(encoding="utf-8")
            for key in jwt.PyJWKSet.from_json(data).keys:
                if key.key_type != "RSA" or key.algorithm_name != "RS256":
                    continue
                if key.public_key_use not in (None, "sig") or not hasattr(key.key, "public_bytes"):
                    continue
                if key.key_id in self.local:
                    raise ValueError("duplicate key ID in local JWKS")
                pem = key.key.public_bytes(
                    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
                )
                self.local[key.key_id] = _quiet_verifier(
                    public_key=pem, issuer=config.issuer, audience=audience
                )
            if not self.local:
                raise ValueError("local JWKS must contain an RSA signing public key")

    async def authenticate(self, token: str) -> tuple[Principal, list[str]] | None:
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if header.get("alg") != "RS256" or (kid is not None and not isinstance(kid, str)):
                return None
            verifier = self.remote or self.local.get(kid)
            if verifier is None and kid is None and len(self.local) == 1:
                verifier = next(iter(self.local.values()))
            if verifier is None:
                return None
            verified = await verifier.verify_token(token)
            if verified is None:
                return None
            now = time.time()
            expiry = verified.claims.get("exp")
            start = verified.claims.get("nbf", 0)
            if not isinstance(expiry, (int, float)) or isinstance(expiry, bool):
                return None
            if not isinstance(start, (int, float)) or isinstance(start, bool):
                return None
            if not start <= now < expiry or expiry == float("inf"):
                return None
            return jwt_principal(verified.claims, self.config), verified.scopes
        except (jwt.PyJWTError, KeyError, ValueError, TypeError, OverflowError):
            return None


class ResourceAuth(BaseHTTPMiddleware):
    """Authenticate every MCP HTTP request, and check tool scopes before dispatch."""

    def __init__(
        self,
        app: Any,
        *,
        verifier: BearerVerifier,
        rules: Mapping[str, Access],
        metadata_url: str,
        metadata_path: str,
    ) -> None:
        super().__init__(app)
        self.verifier = verifier
        self.rules = rules
        self.metadata_url = metadata_url
        self.public_paths = {METADATA, metadata_path, HEALTH}

    def challenge(
        self, status: int, error: str | None = None, scope: str | None = None
    ) -> Response:
        parameters = [f'resource_metadata="{self.metadata_url}"']
        if error is not None:
            parameters.append(f'error="{error}"')
        if scope is not None:
            parameters.append(f'scope="{scope}"')
        return JSONResponse(
            {"error": error or "unauthorized"},
            status,
            headers={"WWW-Authenticate": "Bearer " + ", ".join(parameters)},
        )

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.url.path in self.public_paths:
            return await call_next(request)
        headers = request.headers.getlist("authorization")
        if not headers:
            return self.challenge(401)
        parts = headers[0].split()
        if len(headers) != 1 or len(parts) != 2 or parts[0].lower() != "bearer":
            return self.challenge(401, "invalid_token")
        authenticated = await self.verifier.authenticate(parts[1])
        if authenticated is None:
            return self.challenge(401, "invalid_token")
        principal, scopes = authenticated
        if request.method == "POST":
            try:
                payload = await request.json()
            except (ValueError, RecursionError):
                payload = None  # Let MCP report invalid JSON.
            if isinstance(payload, dict) and payload.get("method") == "tools/call":
                params = payload.get("params")
                name = params.get("name") if isinstance(params, dict) else None
                rule = self.rules.get(name) if isinstance(name, str) else None
                if rule is not None and not rule.allows(principal, scopes):
                    return self.challenge(403, "insufficient_scope", rule.scope)

        request.state.avk_identity = authenticated
        # The raw bearer is unnecessary inside FastMCP, including its tracing and task context.
        request.scope["headers"] = [
            (name, value)
            for name, value in request.scope["headers"]
            if name.lower() != b"authorization"
        ]
        return await call_next(request)


def scoped_tools(
    server: str, factory: Callable[[Principal], object]
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Keep tool signatures and metadata while binding execution to the HTTP principal."""
    service = lru_cache(maxsize=128)(factory)

    def bind(tool: Callable[..., Any]) -> Callable[..., Any]:
        rule = TOOL_ACCESS[server][tool.__name__]

        def requested_method() -> Callable[..., Any]:
            principal, scopes = get_http_request().state.avk_identity
            if not rule.allows(principal, scopes):
                raise PermissionError("insufficient_scope")
            return cast(Callable[..., Any], getattr(service(principal), tool.__name__))

        @wraps(tool)
        def invoke(*args: Any, **kwargs: Any) -> Any:
            return requested_method()(*args, **kwargs)

        @wraps(tool)
        async def invoke_async(*args: Any, **kwargs: Any) -> Any:
            return await requested_method()(*args, **kwargs)

        wrapper = invoke_async if iscoroutinefunction(tool) else invoke
        # Resolve forward annotations in the original method's module.
        hints = get_type_hints(tool, include_extras=True)
        method = signature(tool)
        setattr(  # noqa: B010
            wrapper,
            "__signature__",
            method.replace(
                parameters=[
                    param.replace(annotation=hints.get(param.name, param.annotation))
                    for param in method.parameters.values()
                ],
                return_annotation=hints.get("return", method.return_annotation),
            ),
        )
        wrapper.__annotations__ = hints
        return wrapper

    return bind


Tool = Callable[..., Any]
READ_ONLY = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)


def register_tools(
    server: FastMCP,
    tools: Sequence[Tool],
    *,
    union: bool,
    bind: Callable[[Tool], Tool] | None,
    annotations: ToolAnnotations = READ_ONLY,
) -> None:
    """Publish tools; `union` when each result is one object or a ToolError."""
    meta = {"version": "1.0.0"}
    for tool in tools:
        published = bind(tool) if bind else tool
        if not union:
            server.tool(published, annotations=annotations, meta=meta)
            continue
        # Each member of the result union is an object; say so at the root, so a result or a
        # ToolError passes through without a transport envelope.
        schema = TypeAdapter(get_type_hints(tool)["return"]).json_schema(mode="serialization")
        schema["type"] = "object"
        server.tool(published, annotations=annotations, output_schema=schema, meta=meta)


def http_app(
    server: FastMCP, settings: Settings, name: str, path: str, resource: str | None
) -> StarletteWithLifespan:
    """Stateless Streamable HTTP (JSON responses) at `path`, behind `ResourceAuth`, plus the
    public metadata document (at the root and at the resource-path form) and `/health`."""
    config = settings.remote_mcp
    resource = config.resources.get(name) or config.urls.get(name) or resource
    if not resource:
        raise ValueError("HTTP MCP needs a public resource URL")
    url = urlsplit(resource)
    if (
        url.scheme not in {"https", "http"}
        or not url.hostname
        or url.username is not None
        or url.query
        or url.fragment
        or '"' in resource
        or "\\" in resource
    ):
        raise ValueError("HTTP MCP needs an absolute resource URL without credentials or query")
    if (
        not path.startswith("/")
        or path.rstrip("/") == HEALTH
        or path.rstrip("/") == METADATA
        or path.startswith(METADATA + "/")
    ):
        raise ValueError("invalid or reserved MCP path")
    metadata_path = METADATA + url.path.rstrip("/")
    metadata_url = f"{url.scheme}://{url.netloc}{metadata_path}"
    rules = TOOL_ACCESS[name]

    async def metadata(request: Request) -> Response:
        return JSONResponse(
            {
                "resource": resource,
                "authorization_servers": [config.issuer],
                "scopes_supported": server_scopes(name),
                "bearer_methods_supported": ["header"],
            }
        )

    async def health(request: Request) -> Response:
        return JSONResponse({"status": "ok"})

    app = server.http_app(
        path=path,
        json_response=True,
        stateless_http=True,
        middleware=[
            Middleware(
                ResourceAuth,
                verifier=BearerVerifier(config, name),
                rules=rules,
                metadata_path=metadata_path,
                metadata_url=metadata_url,
            )
        ],
    )
    app.add_route(METADATA, metadata)
    if metadata_path != METADATA:
        app.add_route(metadata_path, metadata)
    app.add_route(HEALTH, health)
    return app


def server_args(program: str, server: str, argv: Sequence[str] | None) -> argparse.Namespace:
    """`--transport stdio|http` (stdio by default, unchanged), `--host`, `--port`, `--path`."""
    parser = argparse.ArgumentParser(
        prog=program,
        description="Serve over stdio (the default) or Streamable HTTP with bearer-token checks.",
    )
    parser.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORTS[server])
    parser.add_argument("--path", default="/mcp")
    return parser.parse_args(argv)


def run_http(
    args: argparse.Namespace,
    build: Callable[..., StarletteWithLifespan],
    settings: Settings,
) -> None:
    """Serve `build(settings, ...)` with uvicorn. The resource URL defaults to the bind address;
    set `AVK_AGENTS_AUTH_RESOURCE_<SERVER>` when clients reach the server by another URL."""
    host = "127.0.0.1" if args.host == "0.0.0.0" else args.host
    if ":" in host:
        host = f"[{host}]"
    resource = f"http://{host}:{args.port}{args.path}"
    app = build(settings, path=args.path, resource=resource)
    uvicorn.run(app, host=args.host, port=args.port, access_log=False)
