"""Development-only OAuth credentials and JWKS for the invented demo (plan 12 and 15)."""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import os
import secrets
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import uvicorn
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from fastmcp.server.auth.providers.jwt import RSAKeyPair
from jwt.algorithms import RSAAlgorithm
from pydantic import SecretStr
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from avk_agents.config import Settings
from avk_agents.mcp_servers.scopes import TOOL_ACCESS
from avk_agents.schemas.tools import Principal

TTL = 300
KID = "avk-development"
DEMO_USERS = (
    Principal(user_id="local-user"),
    Principal(user_id="demo-requester"),
    Principal(user_id="demo-reviewer", role="reviewer"),
    Principal(user_id="cli-reviewer", role="reviewer"),
)


def require_dev() -> None:
    if os.environ.get("AVK_AGENTS_ENV", "dev") != "dev":
        raise ValueError("Development only: dev-issuer requires AVK_AGENTS_ENV=dev or unset")


def _write(path: Path, data: str, *, replace: bool = False) -> None:
    """Publish complete files with workspace-owner permissions, including on refresh."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, filename = tempfile.mkstemp(dir=path.parent)
    pending = Path(filename)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(data)
        if replace:
            pending.replace(path)
        else:
            try:
                os.link(pending, path)
            except FileExistsError:
                pass
    finally:
        pending.unlink(missing_ok=True)


class DevIssuer:
    """Stable development keys and one confidential client per demo principal."""

    def __init__(self, settings: Settings, credentials: Path | None = None) -> None:
        require_dev()
        self.config = settings.remote_mcp
        if not self.config.issuer or set(self.config.audiences) != set(TOOL_ACCESS):
            raise ValueError("Development only: configure the issuer and all three audiences")
        self.issuer = self.config.issuer
        self.audiences = self.config.audiences
        self.folder = settings.home / "dev-issuer"
        self.principals = {principal.user_id: principal for principal in DEMO_USERS}
        self.principals[settings.principal.user_id] = settings.principal

        key_path = self.folder / "development-signing.pem"
        if not key_path.exists():
            generated = RSAKeyPair.generate()
            _write(key_path, generated.private_key.get_secret_value())
        private_pem = key_path.read_bytes()
        private = serialization.load_pem_private_key(private_pem, password=None)
        if not isinstance(private, RSAPrivateKey):
            raise ValueError("Development only: the signing key must be RSA")
        public = private.public_key()
        self.key = RSAKeyPair(
            private_key=SecretStr(private_pem.decode()),
            public_key=public.public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            ).decode(),
        )
        self.jwks = {
            "keys": [
                {
                    **RSAAlgorithm.to_jwk(public, as_dict=True),
                    "kid": KID,
                    "alg": "RS256",
                    "use": "sig",
                }
            ]
        }
        _write(self.folder / "jwks.json", json.dumps(self.jwks), replace=True)

        self.credentials_path = credentials or self.folder / "clients.json"
        if not self.credentials_path.exists():
            _write(
                self.credentials_path,
                json.dumps(
                    {
                        user: {
                            "client_id": secrets.token_urlsafe(18),
                            "client_secret": secrets.token_urlsafe(32),
                        }
                        for user in self.principals
                    }
                ),
            )
        self.clients = json.loads(self.credentials_path.read_text(encoding="utf-8"))

    def _scopes(self, principal: Principal, server: str) -> set[str]:
        allowed = {
            rule.scope
            for rule in TOOL_ACCESS[server].values()
            if rule.role is None or rule.role == principal.role
        }
        if principal.role == "viewer":
            allowed.discard("avk:compute")
        return allowed

    def mint(self, principal: Principal, server: str, allowed: set[str]) -> str:
        return self.key.create_token(
            subject=principal.user_id,
            issuer=self.issuer,
            audience=self.audiences[server],
            scopes=sorted(allowed),
            expires_in_seconds=TTL,
            additional_claims={
                self.config.role_claim: principal.role,
                self.config.products_claim: principal.products,
                self.config.legal_entities_claim: principal.legal_entities,
            },
            kid=KID,
        )

    def write_tokens(self) -> Path:
        path = self.config.token_file or self.folder / "tokens.json"
        _write(
            path,
            json.dumps(
                {
                    user: {
                        name: self.mint(principal, name, self._scopes(principal, name))
                        for name in self.audiences
                    }
                    for user, principal in self.principals.items()
                }
            ),
            replace=True,
        )
        return path

    def _client(self, header: str) -> Principal | None:
        scheme, _, raw = header.partition(" ")
        if scheme.lower() != "basic":
            return None
        try:
            client_id, secret = base64.b64decode(raw, validate=True).split(b":", 1)
        except (binascii.Error, ValueError):
            return None
        for user, record in self.clients.items():
            if hmac.compare_digest(record["client_id"].encode(), client_id) and hmac.compare_digest(
                record["client_secret"].encode(), secret
            ):
                return self.principals.get(user)
        return None

    async def _token(self, request: Request) -> JSONResponse:
        principal = self._client(request.headers.get("authorization", ""))
        if principal is None:
            return JSONResponse(
                {"error": "invalid_client"}, 401, headers={"WWW-Authenticate": "Basic"}
            )
        try:
            form = parse_qs((await request.body()).decode(), max_num_fields=8)
        except ValueError:
            return JSONResponse({"error": "invalid_request"}, 400)
        if form.get("grant_type") != ["client_credentials"]:
            return JSONResponse({"error": "unsupported_grant_type"}, 400)
        resource = form.get("resource")
        resources: Mapping[str, Any] = {
            name: self.config.resources.get(name) or self.config.urls.get(name) or audience
            for name, audience in self.audiences.items()
        }
        server = next((name for name, url in resources.items() if resource == [url]), None)
        if server is None:
            return JSONResponse({"error": "invalid_target"}, 400)
        allowed = self._scopes(principal, server)
        requested = set(" ".join(form.get("scope", [])).split()) or allowed
        if not requested <= allowed:
            return JSONResponse({"error": "invalid_scope"}, 400)
        return JSONResponse(
            {
                "access_token": self.mint(principal, server, requested),
                "token_type": "Bearer",
                "expires_in": TTL,
            },
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
        )

    def app(self) -> Starlette:
        require_dev()

        async def jwks(request: Request) -> JSONResponse:
            return JSONResponse(self.jwks)

        async def metadata(request: Request) -> JSONResponse:
            return JSONResponse(
                {
                    "issuer": self.issuer,
                    "token_endpoint": f"{self.issuer}/token",
                    "jwks_uri": f"{self.issuer}/jwks.json",
                    "grant_types_supported": ["client_credentials"],
                    "token_endpoint_auth_methods_supported": ["client_secret_basic"],
                    "development_only": True,
                }
            )

        return Starlette(
            routes=[
                Route("/jwks.json", jwks),
                Route("/.well-known/oauth-authorization-server", metadata),
                Route("/token", self._token, methods=["POST"]),
            ]
        )


def run(settings: Settings, *, serve: bool, host: str, port: int, credentials: Path | None) -> int:
    """Prepare demo credentials, then either write token files or run the local issuer."""
    try:
        issuer = DevIssuer(settings, credentials)
    except ValueError as error:
        print(str(error))
        return 2
    print("Development only: JWKS and client credentials are set in the workspace.")
    if serve:
        uvicorn.run(issuer.app(), host=host, port=port, access_log=False)
    else:
        issuer.write_tokens()
        print("Development only: token file is set. Tokens expire in five minutes.")
    return 0
