"""The three tool servers over stdio and Streamable HTTP (plan sections 6.0, 12 and 15; WP19).

Cross-server checks: stdio stays the default and unchanged; the one scope table covers exactly
the tools each server registers and is the table `docs/interfaces.md` prints; every server
challenges a request without a bearer and publishes its protected-resource metadata. No network:
in-process ASGI and keys generated here.
"""

import asyncio
import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastmcp import Client, FastMCP
from fastmcp.server.auth.providers.jwt import RSAKeyPair
from jwt.algorithms import RSAAlgorithm

from avk_agents.config import RemoteMCP, Settings
from avk_agents.mcp_servers import http as resource_server
from avk_agents.mcp_servers.actuarial_data import server as data
from avk_agents.mcp_servers.methodology_docs import server as docs
from avk_agents.mcp_servers.scopes import TOOL_ACCESS, access_table, granted_scopes
from avk_agents.mcp_servers.valuation_engine import server as engine
from avk_agents.service import cli

INTERFACES = Path(__file__).resolve().parents[1] / "docs" / "interfaces.md"
ISSUER = "https://issuer.test"
MODULES: dict[str, Any] = {"data": data, "engine": engine, "docs": docs}
CLI_NAMES = {"data": "actuarial-data", "engine": "valuation-engine", "docs": "methodology-docs"}
METADATA = "/.well-known/oauth-protected-resource"


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[tuple[str, dict[str, Any]]]:
    """Record `FastMCP.run` instead of serving; refuse the HTTP path outright."""
    runs: list[tuple[str, dict[str, Any]]] = []

    def run(self: FastMCP, transport: str = "stdio", **kwargs: Any) -> None:
        runs.append((transport, kwargs))

    def no_http(*args: object) -> None:
        raise AssertionError("stdio must not start the HTTP server")

    monkeypatch.setattr(FastMCP, "run", run)
    for module in MODULES.values():
        monkeypatch.setattr(module, "run_http", no_http)
    monkeypatch.setattr(docs, "build_index", lambda settings: None)
    monkeypatch.setenv("AVK_AGENTS_HOME", str(tmp_path))
    monkeypatch.setenv("AVK_AGENTS_ENGINE_WORKER", "0")
    return runs


@pytest.mark.parametrize("server", sorted(MODULES))
def test_stdio_is_the_default_and_unchanged(
    server: str, served: list[tuple[str, dict[str, Any]]]
) -> None:
    MODULES[server].main([])
    MODULES[server].main(["--transport", "stdio"])
    assert cli.main(["mcp", CLI_NAMES[server]]) == 0
    # The same call as before WP19: FastMCP's stdio transport without the banner.
    assert served == [("stdio", {"show_banner": False})] * 3


def test_http_ports_default_per_server() -> None:
    ports = {s: resource_server.server_args("x", s, ["--transport", "http"]).port for s in MODULES}
    assert ports == {"data": 8771, "engine": 8772, "docs": 8773}
    assert resource_server.server_args("x", "data", []).transport == "stdio"


def http_settings(tmp_path: Path, keys: RSAKeyPair) -> Settings:
    public = RSAAlgorithm(RSAAlgorithm.SHA256).prepare_key(keys.public_key)
    jwks = tmp_path / "jwks.json"
    jwks.write_text(json.dumps({"keys": [RSAAlgorithm.to_jwk(public, as_dict=True)]}))
    audiences = {server: f"https://{server}.test/mcp" for server in MODULES}
    config = RemoteMCP(issuer=ISSUER, jwks=str(jwks), audiences=audiences, resources=audiences)
    return replace(Settings.from_env(tmp_path), remote_mcp=config, model_provider="offline")


def test_the_scope_table_covers_every_registered_tool(tmp_path: Path) -> None:
    settings = http_settings(tmp_path, RSAKeyPair.generate())

    async def names(server: FastMCP) -> set[str]:
        async with Client(server) as client:
            return {tool.name for tool in await client.list_tools()}

    for name, module in MODULES.items():
        assert asyncio.run(names(module.build_server(settings))) == set(TOOL_ACCESS[name])


def test_interfaces_prints_the_scope_table() -> None:
    text = INTERFACES.read_text(encoding="utf-8")
    start = text.index("<!-- scope-table:start -->") + len("<!-- scope-table:start -->")
    end = text.index("<!-- scope-table:end -->")
    assert text[start:end].strip() == access_table()


def test_role_grants() -> None:
    """Hand-derived from the table: reads for everyone, compute for requesters and up, and
    approve for reviewers and admins; a requester's issue_approval rides on avk:compute."""
    assert granted_scopes("viewer", "engine") == ["avk:read"]
    assert granted_scopes("requester", "engine") == ["avk:compute", "avk:read"]
    assert granted_scopes("reviewer", "engine") == ["avk:approve", "avk:compute", "avk:read"]
    assert granted_scopes("admin", "engine") == ["avk:approve", "avk:compute", "avk:read"]
    for role in ("viewer", "requester", "reviewer", "admin"):
        assert granted_scopes(role, "data") == granted_scopes(role, "docs") == ["avk:read"]


@pytest.mark.parametrize("server", sorted(MODULES))
def test_each_server_challenges_and_describes_itself(server: str, tmp_path: Path) -> None:
    keys = RSAKeyPair.generate()
    settings = http_settings(tmp_path, keys)
    resource = f"https://{server}.test/mcp"
    build: Callable[..., Any] = MODULES[server].build_http_app

    async def exercise() -> None:
        app = build(settings)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=f"https://{server}.test"
        ) as client:
            missing = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1})
            assert missing.status_code == 401
            # RFC 6750: no error code when the request carried no credential at all.
            assert missing.headers["WWW-Authenticate"] == (
                f'Bearer resource_metadata="https://{server}.test{METADATA}/mcp"'
            )
            garbled = await client.post("/mcp", headers={"Authorization": "Bearer x.y.z"})
            assert 'error="invalid_token"' in garbled.headers["WWW-Authenticate"]
            for path in (METADATA, f"{METADATA}/mcp"):
                document = (await client.get(path)).json()
                assert document == {
                    "resource": resource,
                    "authorization_servers": [ISSUER],
                    "scopes_supported": sorted(
                        {g.scope for rule in TOOL_ACCESS[server].values() for g in rule.grants}
                    ),
                    "bearer_methods_supported": ["header"],
                }
            assert (await client.get("/health")).json() == {"status": "ok"}

    asyncio.run(exercise())
