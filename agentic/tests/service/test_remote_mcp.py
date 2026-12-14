"""Run an offline demo thread through three HTTP resource servers (plan 6.0 and 12)."""

import asyncio
from contextlib import AsyncExitStack
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastmcp.server.auth.providers.jwt import JWTVerifier
from fastmcp.server.http import StarletteWithLifespan

from avk_agents.agents.fixtures.world import DemoWorld, jsonable
from avk_agents.agents.tools import DATA, DOCS, ENGINE
from avk_agents.config import RemoteMCP, Settings
from avk_agents.mcp_servers import http as resource_server
from avk_agents.mcp_servers.actuarial_data.server import build_server as data_server
from avk_agents.mcp_servers.http import http_app, scoped_tools
from avk_agents.mcp_servers.methodology_docs.server import build_server as docs_server
from avk_agents.mcp_servers.scopes import TOOL_ACCESS
from avk_agents.mcp_servers.valuation_engine.server import build_server as engine_server
from avk_agents.schemas.service import AskRequest, ResumeRequest
from avk_agents.schemas.tools import Principal
from avk_agents.service import cli
from avk_agents.service.dev_issuer import DevIssuer
from avk_agents.service.mcp_tokens import TokenFileProvider, TokenUnavailable
from avk_agents.service.threads import ThreadManager
from avk_agents.service.wiring import Wiring
from tests.agents.support import Q1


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
    config = RemoteMCP(
        issuer="https://issuer.test",
        audiences={server: f"https://{server}.test/mcp" for server in TOOL_ACCESS},
    )
    settings = replace(Settings.from_env(tmp_path), remote_mcp=config)
    issuer = DevIssuer(settings)
    provider = TokenFileProvider(config, issuer.write_tokens())
    reviewer = Principal(user_id="demo-reviewer", role="reviewer")

    async def exercise() -> None:
        assert await provider.token("data", reviewer) != await provider.token("engine", reviewer)
        with pytest.raises(TokenUnavailable):
            await provider.token("engine", Principal(user_id="demo-reviewer"))
        with pytest.raises(TokenUnavailable):
            await provider.token("engine", Principal(user_id="unprovisioned"))

    asyncio.run(exercise())


@pytest.mark.integration
def test_offline_demo_thread_over_http(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AVK_AGENTS_ENV", raising=False)
    issuer_url = "https://issuer.test"
    urls = {server: f"https://{server}.test/mcp" for server in TOOL_ACCESS}
    requester = Principal(user_id="demo-requester")
    reviewer = Principal(user_id="demo-reviewer", role="reviewer")
    config = RemoteMCP(
        urls=urls,
        issuer=issuer_url,
        audiences=urls,
        jwks=f"{issuer_url}/jwks.json",
        credentials_file=tmp_path / "dev-issuer" / "clients.json",
        token_endpoint=f"{issuer_url}/token",
    )
    settings = replace(
        Settings.from_env(tmp_path),
        remote_mcp=config,
        model_provider="offline",
        principal=Principal(user_id="local-user"),
    ).ensure()
    issuer = DevIssuer(settings)
    minted_for: set[tuple[Principal, str]] = set()
    mint = issuer.mint

    def record_mint(principal: Principal, server: str, scopes: set[str]) -> str:
        minted_for.add((principal, server))
        return mint(principal, server, scopes)

    monkeypatch.setattr(issuer, "mint", record_mint)
    issuer_app = issuer.app()
    world = DemoWorld()
    calls: list[tuple[str, str, Principal]] = []

    class DemoMethods:
        """Supply invented results behind the actual FastMCP tool schemas and auth."""

        def __init__(self, server: str, principal: Principal) -> None:
            self.server = server
            self.principal = principal

        def __getattr__(self, name: str) -> Any:
            def invoke(**arguments: Any) -> Any:
                calls.append((self.server, name, self.principal))
                if name == "issue_approval":
                    arguments.pop("requester", None)
                return getattr(world, name)(**jsonable(arguments))

            if name == "wait_job":

                async def wait(**arguments: Any) -> Any:
                    return invoke(**arguments)

                return wait
            return invoke

    def demo_bind(server: str) -> Any:
        return scoped_tools(server, lambda principal: DemoMethods(server, principal))

    apps: dict[str, StarletteWithLifespan] = {}

    async def dispatch(request: httpx.Request) -> httpx.Response:
        app = issuer_app if request.url.host == "issuer.test" else apps[request.url.host]
        return await httpx.ASGITransport(app=app).handle_async_request(request)

    def factory(**kwargs: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(dispatch), **kwargs)

    async def exercise() -> None:
        async with AsyncExitStack() as stack:
            jwks_client = await stack.enter_async_context(
                httpx.AsyncClient(transport=httpx.ASGITransport(app=issuer_app))
            )
            monkeypatch.setattr(
                resource_server, "JWTVerifier", partial(JWTVerifier, http_client=jwks_client)
            )
            for server, build in (
                ("data", data_server),
                ("engine", engine_server),
                ("docs", docs_server),
            ):
                apps[f"{server}.test"] = http_app(
                    build(settings, bind=demo_bind(server)), settings, server, "/mcp", None
                )
            for app in apps.values():
                await stack.enter_async_context(app.lifespan(app))
            wiring = Wiring(settings, worker=False, http_client_factory=factory)
            manager = ThreadManager(wiring)
            await manager.start()
            try:
                for info, server in zip(
                    wiring.server_info(), ("data", "engine", "docs"), strict=True
                ):
                    assert info.transport == "http"
                    assert set(info.tools) == set(TOOL_ACCESS[server])
                assert [info.name for info in wiring.server_info()] == [DATA, ENGINE, DOCS]
                started = await manager.ask(AskRequest(question=Q1), requester)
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
                        reviewer if decider else requester,
                    )
                    await manager.wait(started.thread_id)
                    view = await manager.view(started.thread_id)
                assert view.summary.status == "answered", view
                assert view.audit is not None and view.audit.verdict == "pass"
                assert view.answer is not None and view.evidence
            finally:
                await manager.close()
                await wiring.close()

    asyncio.run(exercise())
    assert {server for server, _, _ in calls} == set(TOOL_ACCESS)
    assert world.approvals
    assert {server for principal, server in minted_for if principal == reviewer} == {"engine"}
    for _, name, principal in calls:
        assert principal == (reviewer if name == "issue_approval" else requester)
