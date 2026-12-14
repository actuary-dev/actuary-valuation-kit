"""Approval scopes and binding over Streamable HTTP (plan 6.0, 6.1 and 15 R8; WP19).

The engine runs behind its real HTTP resource server (in-process ASGI, keys generated here). Each
token's principal gets its own service on the shared test workspace, as separate callers do.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any, cast

import httpx
import pytest
from fastmcp.server.auth.providers.jwt import RSAKeyPair
from jwt.algorithms import RSAAlgorithm

from avk_agents.config import RemoteMCP, Settings
from avk_agents.jobs.limits import Limits
from avk_agents.mcp_servers.scopes import TOOL_ACCESS
from avk_agents.mcp_servers.valuation_engine.composite import Plan
from avk_agents.mcp_servers.valuation_engine.server import build_http_app
from avk_agents.mcp_servers.valuation_engine.service import ValuationEngineService
from avk_agents.schemas.tools import Principal, ToolError

from .conftest import ServiceFactory, Templates

ISSUER = "https://issuer.example"
RESOURCE = "https://engine.example/mcp"
Call = Callable[[str, str, dict[str, Any]], Awaitable[httpx.Response]]


def http_settings(settings: Settings, key: RSAKeyPair) -> Settings:
    public = RSAAlgorithm(RSAAlgorithm.SHA256).prepare_key(key.public_key)
    jwks = settings.home / "jwks.json"
    jwks.write_text(json.dumps({"keys": [RSAAlgorithm.to_jwk(public, as_dict=True)]}))
    config = RemoteMCP(issuer=ISSUER, jwks=str(jwks), audiences={"engine": RESOURCE})
    return replace(settings, remote_mcp=config)


def minter(key: RSAKeyPair) -> Callable[..., str]:
    def mint(
        user: str,
        role: str,
        *scopes: str,
        products: list[str] | None = None,
        legal_entities: list[str] | None = None,
    ) -> str:
        return key.create_token(
            subject=user,
            issuer=ISSUER,
            audience=RESOURCE,
            scopes=list(scopes),
            additional_claims={
                "role": role,
                "products": products,
                "legal_entities": legal_entities,
            },
        )

    return mint


@asynccontextmanager
async def engine_client(
    settings: Settings, factory: Callable[[Principal], ValuationEngineService]
) -> AsyncIterator[Call]:
    app = build_http_app(settings, resource=RESOURCE, service_factory=factory)
    async with (
        app.lifespan(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client,
    ):

        async def call(signed: str, method: str, params: dict[str, Any]) -> httpx.Response:
            return await client.post(
                RESOURCE,
                headers={
                    "Authorization": f"Bearer {signed}",
                    "Accept": "application/json, text/event-stream",
                },
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            )

        yield call


def result(response: httpx.Response) -> dict[str, Any]:
    content: dict[str, Any] = response.json()["result"]["structuredContent"]
    return content


def test_reviewer_approval_is_bound_to_requester(
    settings: Settings,
    make_service: ServiceFactory,
    demo_templates: Templates,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A cold TERM run is heavy, so it needs a reviewer (limits.classify: cold compile risk)."""
    key = RSAKeyPair.generate()
    settings = http_settings(settings, key)
    mint = minter(key)

    def factory(principal: Principal) -> ValuationEngineService:
        service = make_service(
            user=principal.user_id,
            role=principal.role,
            cold=lambda products: ["TERM"],
            limits=Limits().with_role("requester", allow_cold_compile=True),
        )
        service.principal = principal
        service.enforce_run_entitlements = True
        return service

    alice = mint("alícia", "requester", "avk:compute")  # a non-ASCII subject (approvals.verify)
    bob = mint("bob", "requester", "avk:compute")
    reviewer = mint("reviewer", "reviewer", "avk:approve")
    approver_without_role = mint("bob", "requester", "avk:approve")
    reader = mint("reader", "reviewer", "avk:read")
    narrowed = mint("reviewer", "reviewer", "avk:read", products=["UNIT_LINKED"])
    args = {
        "spec": {
            "template_id": demo_templates.opening("TERM"),
            "run_type": "Valuation",
            "product": "TERM",
        },
        "purpose": "cold opening run",
    }

    async def exercise() -> None:
        async with engine_client(settings, factory) as rpc:

            async def call(signed: str, name: str, arguments: dict[str, Any]) -> httpx.Response:
                return await rpc(signed, "tools/call", {"name": name, "arguments": arguments})

            tool_list = await rpc(reader, "tools/list", {})
            assert {t["name"] for t in tool_list.json()["result"]["tools"]} == set(
                TOOL_ACCESS["engine"]
            )
            for name, rule in TOOL_ACCESS["engine"].items():
                if rule.scope == "avk:read":
                    continue
                denial = await call(reader, name, {})
                assert denial.status_code == 403
                assert f'scope="{rule.scope}"' in denial.headers["WWW-Authenticate"]

            waiting = result(await call(alice, "submit_run", args))
            assert waiting["state"] == "awaiting_approval"
            job_args = {"job_id": waiting["job_id"]}
            assert result(await call(reader, "get_job", job_args))["job_id"] == waiting["job_id"]
            assert result(await call(narrowed, "get_job", job_args))["code"] == "not_found"
            approval_args = {"spec_sha256": waiting["spec_sha256"], "decision": "approve"}
            # avk:approve without the reviewer role, and the role without the scope: 403.
            denied = await call(approver_without_role, "issue_approval", approval_args)
            assert denied.status_code == 403
            assert (await call(reader, "issue_approval", approval_args)).status_code == 403
            # A requester's own confirmation passes the gate (avk:compute) but this job needs a
            # reviewer, so the engine refuses it.
            own = result(await call(alice, "issue_approval", approval_args))
            assert (
                own["code"] == "not_entitled" and "needs approval by a reviewer" in own["message"]
            )
            record = result(await call(reviewer, "issue_approval", approval_args))
            assert record["decided_by"] == "reviewer"
            approval = record["approval_token"]
            approved_args = {**args, "approval_token": approval}
            refused = result(await call(bob, "submit_run", approved_args))
            assert refused["state"] == "awaiting_approval"
            assert "approval token is for another user" in caplog.text
            assert approval not in caplog.text
            accepted = result(await call(alice, "submit_run", approved_args))
            assert accepted["state"] == "queued"

    asyncio.run(exercise())


def test_requester_confirms_only_their_own_request(
    settings: Settings, make_service: ServiceFactory, demo_templates: Templates
) -> None:
    """With `light_policies=0` a warm demo run is "standard", so it needs requester approval
    (limits.classify): its submitter confirms it with avk:compute; another requester cannot."""
    key = RSAKeyPair.generate()
    settings = http_settings(settings, key)
    mint = minter(key)

    def factory(principal: Principal) -> ValuationEngineService:
        service = make_service(
            user=principal.user_id,
            role=principal.role,
            limits=Limits().with_role("requester", light_policies=0),
        )
        service.principal = principal
        service.enforce_run_entitlements = True
        return service

    alice = mint("alice", "requester", "avk:read", "avk:compute")
    bob = mint("bob", "requester", "avk:read", "avk:compute")
    restricted = mint("carol", "requester", "avk:compute", legal_entities=["entity-a"])
    args = {
        "spec": {
            "template_id": demo_templates.opening("TERM"),
            "run_type": "Valuation",
            "product": "TERM",
        },
        "purpose": "opening run",
    }

    async def exercise() -> None:
        async with engine_client(settings, factory) as rpc:

            async def call(signed: str, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
                response = await rpc(signed, "tools/call", {"name": name, "arguments": arguments})
                assert response.status_code == 200
                return result(response)

            waiting = await call(alice, "submit_run", args)
            assert waiting["state"] == "awaiting_approval"
            approval_args = {"spec_sha256": waiting["spec_sha256"], "decision": "approve"}
            # Alice's job is not Bob's to see, so over HTTP it does not exist for him.
            other = await call(bob, "issue_approval", approval_args)
            assert other["code"] == "not_found"
            own = await call(alice, "issue_approval", approval_args)
            assert own["decided_by"] == "alice" and own["role"] == "requester"
            approved = {**args, "approval_token": own["approval_token"]}
            assert (await call(alice, "submit_run", approved))["state"] == "queued"
            # The demo policy table has no legal-entity column, so validation already refuses an
            # entity-restricted caller (G-11); the next test covers the HTTP rule behind it.
            refused = await call(restricted, "submit_run", args)
            assert refused["code"] == "not_entitled"

    asyncio.run(exercise())


def test_entity_restricted_callers_start_no_run_over_http(make_service: ServiceFactory) -> None:
    """Over HTTP, runs carry no legal-entity coverage, so a caller restricted to legal entities
    could never read a run it started: every submission stops before the plan is assessed."""
    service = make_service(user="carol")
    service.principal = Principal(user_id="carol", legal_entities=("entity-a",))
    service.enforce_run_entitlements = True
    refused = service._submit("submit_aoc", cast(Plan, None), "a purpose", None, "0" * 64)
    assert isinstance(refused, ToolError) and refused.code == "not_entitled"
    assert "legal-entity coverage" in refused.message
    service.enforce_run_entitlements = False  # in process (stdio, the service): unchanged
    with pytest.raises(AttributeError):  # it goes on to assess the (absent) plan
        service._submit("submit_aoc", cast(Plan, None), "a purpose", None, "0" * 64)
