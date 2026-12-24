"""The agent side of the remote tool servers (plan sections 6.0, 12 and 15; WP19).

Every server here is an in-process ASGI app reached through an httpx transport, and every key is
generated inside the test: no network. The tools answer from the invented demo world behind the
servers' real tool schemas, scope checks and token verification.
"""

import asyncio
import json
import logging
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from fastmcp.server.auth.providers.jwt import JWTVerifier, RSAKeyPair
from fastmcp.server.http import StarletteWithLifespan
from jwt.algorithms import RSAAlgorithm

from avk_agents.agents.fixtures.world import DemoWorld, jsonable
from avk_agents.agents.gateway import ToolCallFailed
from avk_agents.agents.tools import DATA, DOCS, ENGINE
from avk_agents.config import RemoteMCP, Settings
from avk_agents.mcp_servers import http as resource_server
from avk_agents.mcp_servers.actuarial_data.server import build_server as data_server
from avk_agents.mcp_servers.http import http_app, scoped_tools
from avk_agents.mcp_servers.methodology_docs.server import build_server as docs_server
from avk_agents.mcp_servers.scopes import TOOL_ACCESS, granted_scopes
from avk_agents.mcp_servers.valuation_engine.server import build_server as engine_server
from avk_agents.schemas.service import AskRequest, ResumeRequest
from avk_agents.schemas.tools import Principal
from avk_agents.service import cli
from avk_agents.service.dev_issuer import DevIssuer
from avk_agents.service.mcp_tokens import (
    ClientCredentialsProvider,
    TokenFileProvider,
    TokenUnavailable,
)
from avk_agents.service.threads import ThreadManager
from avk_agents.service.wiring import PrincipalGateway, Wiring, acting_as
from tests.agents.support import Q1

ISSUER = "https://issuer.test"
URLS = {server: f"https://{server}.test/mcp" for server in TOOL_ACCESS}
REQUESTER = Principal(user_id="demo-requester")
REVIEWER = Principal(user_id="demo-reviewer", role="reviewer")
VIEWER = Principal(user_id="demo-viewer", role="viewer")
Calls = list[tuple[str, str, Principal]]


class DemoMethods:
    """Invented demo results behind the real FastMCP tool schemas and auth, per principal."""

    def __init__(self, world: DemoWorld, calls: Calls, server: str, principal: Principal):
        self.world = world
        self.calls = calls
        self.server = server
        self.principal = principal

    def __getattr__(self, name: str) -> Any:
        def invoke(**arguments: Any) -> Any:
            self.calls.append((self.server, name, self.principal))
            if name == "issue_approval":
                arguments.pop("requester", None)
            return getattr(self.world, name)(**jsonable(arguments))

        if name == "wait_job":

            async def wait(**arguments: Any) -> Any:
                return invoke(**arguments)

            return wait
        return invoke


def demo_apps(settings: Settings, world: DemoWorld, calls: Calls) -> dict[str, Any]:
    """The three HTTP resource servers, keyed by host, each binding tools per principal."""
    apps: dict[str, StarletteWithLifespan] = {}
    for server, build in (("data", data_server), ("engine", engine_server), ("docs", docs_server)):
        bind = scoped_tools(server, partial(DemoMethods, world, calls, server))
        apps[f"{server}.test"] = http_app(
            build(settings, bind=bind), settings, server, "/mcp", None
        )
    return apps


class Router(httpx.AsyncBaseTransport):
    """Route each host to its ASGI app; `drop` refuses the next tool call to one host."""

    def __init__(self, apps: dict[str, Any]) -> None:
        self.apps = apps
        self.drop: str | None = None
        self.token_posts = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            self.token_posts += 1
        if self.drop == request.url.host and b'"tools/call"' in request.content:
            self.drop = None
            raise httpx.ConnectError("connection refused", request=request)
        app = self.apps[request.url.host]
        return await httpx.ASGITransport(app=app).handle_async_request(request)


def local_keys(tmp_path: Path) -> tuple[RSAKeyPair, Path]:
    keys = RSAKeyPair.generate()
    public = RSAAlgorithm(RSAAlgorithm.SHA256).prepare_key(keys.public_key)
    jwks = tmp_path / "jwks.json"
    jwks.write_text(json.dumps({"keys": [RSAAlgorithm.to_jwk(public, as_dict=True)]}))
    return keys, jwks


def mint(keys: RSAKeyPair, principal: Principal, server: str) -> str:
    """A token with exactly the scopes `granted_scopes` gives the principal's role."""
    return keys.create_token(
        subject=principal.user_id,
        issuer=ISSUER,
        audience=URLS[server],
        scopes=granted_scopes(principal.role, server),
        additional_claims={"role": principal.role, "products": None, "legal_entities": None},
    )


def token_file_settings(tmp_path: Path, *principals: Principal) -> tuple[Settings, list[str]]:
    """Settings whose agent reaches all three servers by URL with a development token file."""
    keys, jwks = local_keys(tmp_path)
    tokens = {p.user_id: {s: mint(keys, p, s) for s in TOOL_ACCESS} for p in principals}
    token_file = tmp_path / "tokens.json"
    token_file.write_text(json.dumps(tokens))
    config = RemoteMCP(
        urls=URLS, audiences=URLS, issuer=ISSUER, jwks=str(jwks), token_file=token_file
    )
    settings = replace(
        Settings.from_env(tmp_path),
        remote_mcp=config,
        model_provider="offline",
        principal=principals[0],
    ).ensure()
    return settings, [t for by_server in tokens.values() for t in by_server.values()]


def run(exercise: Callable[[], Any]) -> None:
    asyncio.run(exercise())


def test_dev_issuer_cli_is_development_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AVK_AGENTS_HOME", str(tmp_path))
    monkeypatch.setenv("AVK_AGENTS_ENV", "production")
    assert cli.main(["dev-issuer"]) == 2
    assert "Development only" in capsys.readouterr().out
    assert not (tmp_path / "dev-issuer").exists()


def test_token_file_routes_by_subject_and_resource(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AVK_AGENTS_ENV", raising=False)
    config = RemoteMCP(issuer=ISSUER, audiences=URLS)
    settings = replace(Settings.from_env(tmp_path), remote_mcp=config)
    issuer = DevIssuer(settings)
    provider = TokenFileProvider(config, issuer.write_tokens())

    async def exercise() -> None:
        data = await provider.token("data", REVIEWER)
        engine = await provider.token("engine", REVIEWER)
        assert data != engine
        claims = jwt.decode(engine.get_secret_value(), options={"verify_signature": False})
        # A reviewer's engine token: every engine scope; the data token reads only.
        assert claims["scope"] == "avk:approve avk:compute avk:read"
        assert claims["aud"] == URLS["engine"] and claims["sub"] == "demo-reviewer"
        assert claims["exp"] - claims["iat"] == 300  # five minutes (dev_issuer.TTL)
        with pytest.raises(TokenUnavailable):  # the file's token says reviewer, not requester
            await provider.token("engine", Principal(user_id="demo-reviewer"))
        with pytest.raises(TokenUnavailable):
            await provider.token("engine", Principal(user_id="unprovisioned"))

    run(exercise)


def test_dev_issuer_token_endpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AVK_AGENTS_ENV", raising=False)
    config = RemoteMCP(issuer=ISSUER, audiences=URLS, urls=URLS)
    issuer = DevIssuer(replace(Settings.from_env(tmp_path), remote_mcp=config))
    client = issuer.clients["demo-requester"]
    basic = (client["client_id"], client["client_secret"])

    async def exercise() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=issuer.app()), base_url=ISSUER
        ) as http:

            async def grant(**form: str) -> httpx.Response:
                fields = {"grant_type": "client_credentials", "resource": URLS["engine"]}
                return await http.post("/token", auth=basic, data={**fields, **form})

            issued = await grant()
            assert issued.status_code == 200
            assert issued.headers["cache-control"] == "no-store"
            assert issued.json()["token_type"] == "Bearer" and issued.json()["expires_in"] == 300
            token = issued.json()["access_token"]
            claims = jwt.decode(token, options={"verify_signature": False})
            assert claims["scope"] == "avk:compute avk:read"  # a requester's engine scopes
            assert (await grant(scope="avk:approve")).json() == {"error": "invalid_scope"}
            elsewhere = await grant(resource="https://elsewhere.test/mcp")
            assert elsewhere.json() == {"error": "invalid_target"}
            password = await grant(grant_type="password")
            assert password.json() == {"error": "unsupported_grant_type"}
            wrong = await http.post(
                "/token", auth=(basic[0], "wrong"), data={"grant_type": "client_credentials"}
            )
            assert wrong.status_code == 401 and wrong.json() == {"error": "invalid_client"}
            metadata = (await http.get("/.well-known/oauth-authorization-server")).json()
            assert metadata["development_only"] is True
            assert metadata["token_endpoint"] == f"{ISSUER}/token"

    run(exercise)


def test_client_credentials_cache_and_check_the_subject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AVK_AGENTS_ENV", raising=False)
    config = RemoteMCP(issuer=ISSUER, audiences=URLS, urls=URLS)
    issuer = DevIssuer(replace(Settings.from_env(tmp_path), remote_mcp=config))
    router = Router({"issuer.test": issuer.app()})
    provider = ClientCredentialsProvider(
        config, f"{ISSUER}/token", issuer.credentials_path, lambda: router
    )
    secrets = [c["client_secret"] for c in issuer.clients.values()]

    async def exercise() -> None:
        first = await provider.token("engine", REQUESTER)
        second = await provider.token("engine", REQUESTER)
        assert first == second and router.token_posts == 1  # cached until 15 s before expiry
        await provider.token("data", REQUESTER)
        assert router.token_posts == 2  # one token per resource
        # The provisioned client is a requester's; a reviewer's call never gets its token.
        with pytest.raises(TokenUnavailable) as refused:
            await provider.token("engine", replace_role(REQUESTER, "reviewer"))
        assert not any(secret in str(refused.value) for secret in secrets)

    run(exercise)


def replace_role(principal: Principal, role: str) -> Principal:
    return Principal.model_validate({**principal.model_dump(), "role": role})


def test_refusal_fails_one_call_and_keeps_the_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A viewer's engine token carries only avk:read (granted_scopes("viewer", "engine")), so
    cancel_job is refused with 403 insufficient_scope; the connection then still answers."""
    monkeypatch.delenv("AVK_AGENTS_ENV", raising=False)
    settings, tokens = token_file_settings(tmp_path, REQUESTER, VIEWER)
    world = DemoWorld()
    calls: Calls = []
    router = Router(demo_apps(settings, world, calls))
    caplog.set_level(logging.DEBUG)

    async def exercise() -> None:
        async with AsyncExitStack() as stack:
            for app in router.apps.values():
                await stack.enter_async_context(app.lifespan(app))
            gateway = PrincipalGateway(settings, http_transport=lambda: router)
            await gateway.start()
            try:
                with acting_as(VIEWER):
                    held = await gateway.held(VIEWER)
                    with pytest.raises(ToolCallFailed) as refused:
                        await gateway.call(ENGINE, "cancel_job", {"job_id": "job_0000000000000000"})
                    error = refused.value.error
                    assert (error.code, error.retryable) == ("not_entitled", False)
                    assert "avk:compute" in error.message
                    capabilities = await gateway.call(ENGINE, "describe_capabilities", {})
                    assert capabilities
                    assert await gateway.held(VIEWER) is held  # the same connection
                with acting_as(REQUESTER):  # another principal's connection is untouched
                    assert await gateway.call(DATA, "list_runs", {})
            finally:
                await gateway.close()

    run(exercise)
    assert ("engine", "cancel_job", VIEWER) not in calls  # refused before the tool ran
    assert ("engine", "describe_capabilities", VIEWER) in calls
    assert ("data", "list_runs", REQUESTER) in calls
    assert not any(token in caplog.text for token in tokens)


def test_a_dropped_connection_is_reopened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AVK_AGENTS_ENV", raising=False)
    settings, _ = token_file_settings(tmp_path, REQUESTER)
    calls: Calls = []
    router = Router(demo_apps(settings, DemoWorld(), calls))

    async def exercise() -> None:
        async with AsyncExitStack() as stack:
            for app in router.apps.values():
                await stack.enter_async_context(app.lifespan(app))
            gateway = PrincipalGateway(settings, http_transport=lambda: router)
            await gateway.start()
            try:
                first = await gateway.held(REQUESTER)
                router.drop = "data.test"  # a restart of the data deployment
                with pytest.raises(ToolCallFailed) as dropped:
                    await gateway.call(DATA, "list_runs", {})
                assert dropped.value.error.code == "unavailable"
                assert dropped.value.error.retryable
                assert await gateway.call(DATA, "list_runs", {})
                assert await gateway.held(REQUESTER) is not first
            finally:
                await gateway.close()

    run(exercise)
    assert calls == [("data", "list_runs", REQUESTER)]


def test_a_principal_without_credentials_is_not_entitled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AVK_AGENTS_ENV", raising=False)
    settings, _ = token_file_settings(tmp_path, REQUESTER)
    router = Router(demo_apps(settings, DemoWorld(), []))
    stranger = Principal(user_id="unprovisioned")

    async def exercise() -> None:
        async with AsyncExitStack() as stack:
            for app in router.apps.values():
                await stack.enter_async_context(app.lifespan(app))
            gateway = PrincipalGateway(settings, http_transport=lambda: router)
            await gateway.start()
            try:
                with acting_as(stranger), pytest.raises(ToolCallFailed) as refused:
                    await gateway.call(DATA, "list_runs", {})
                error = refused.value.error
                assert (error.code, error.retryable) == ("not_entitled", False)
                assert error.message == "no credential is configured for this principal"
            finally:
                await gateway.close()

    run(exercise)


@pytest.mark.integration
def test_offline_demo_thread_over_http(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One demo-world question end to end: offline models, the three HTTP servers, tokens from
    the development issuer's client-credentials endpoint, signatures checked against its JWKS
    URL, and the approval issued by the reviewer who decided the card."""
    monkeypatch.delenv("AVK_AGENTS_ENV", raising=False)
    config = RemoteMCP(
        urls=URLS,
        issuer=ISSUER,
        audiences=URLS,
        jwks=f"{ISSUER}/jwks.json",
        credentials_file=tmp_path / "dev-issuer" / "clients.json",
        token_endpoint=f"{ISSUER}/token",
    )
    settings = replace(
        Settings.from_env(tmp_path),
        remote_mcp=config,
        model_provider="offline",
        principal=Principal(user_id="local-user"),
    ).ensure()
    issuer = DevIssuer(settings)
    minted_for: set[tuple[Principal, str]] = set()
    mint_token = issuer.mint

    def record_mint(principal: Principal, server: str, scopes: set[str]) -> str:
        minted_for.add((principal, server))
        return mint_token(principal, server, scopes)

    monkeypatch.setattr(issuer, "mint", record_mint)
    world = DemoWorld()
    calls: Calls = []
    router = Router({"issuer.test": issuer.app()})

    async def exercise() -> None:
        async with AsyncExitStack() as stack:
            jwks_client = await stack.enter_async_context(httpx.AsyncClient(transport=router))
            monkeypatch.setattr(
                resource_server, "JWTVerifier", partial(JWTVerifier, http_client=jwks_client)
            )
            apps = demo_apps(settings, world, calls)  # verifiers built with the JWKS client
            router.apps.update(apps)
            for app in apps.values():
                await stack.enter_async_context(app.lifespan(app))
            gateway = PrincipalGateway(settings, http_transport=lambda: router)
            wiring = Wiring(settings, worker=False, tools=gateway)
            manager = ThreadManager(wiring)
            await manager.start()
            try:
                for info, server in zip(
                    wiring.server_info(), ("data", "engine", "docs"), strict=True
                ):
                    assert info.transport == "http"
                    assert set(info.tools) == set(TOOL_ACCESS[server])
                assert [info.name for info in wiring.server_info()] == [DATA, ENGINE, DOCS]
                started = await manager.ask(AskRequest(question=Q1), REQUESTER)
                await manager.wait(started.thread_id)
                view = await manager.view(started.thread_id)
                for _ in range(12):
                    if not view.pending:
                        break
                    card = view.pending[0]
                    decision, value, decider = cli.default_decision(card)
                    await manager.resume(
                        started.thread_id,
                        ResumeRequest(
                            interrupt_id=card.interrupt_id, decision=decision, value=value
                        ),
                        REVIEWER if decider else REQUESTER,
                    )
                    await manager.wait(started.thread_id)
                    view = await manager.view(started.thread_id)
                assert view.summary.status == "answered", view
                assert view.audit is not None and view.audit.verdict == "pass"
                assert view.answer is not None and view.evidence
            finally:
                await manager.close()
                await wiring.close()

    run(exercise)
    assert {server for server, _, _ in calls} == set(TOOL_ACCESS)
    assert world.approvals
    assert (REVIEWER, "engine") in minted_for
    for _, name, principal in calls:
        assert principal == (REVIEWER if name == "issue_approval" else REQUESTER)
