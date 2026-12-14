"""Approval scopes and binding over Streamable HTTP (plan 6.0, 6.1 and 15 R8)."""

import asyncio
import json
from dataclasses import replace
from typing import Any

import httpx
import pytest
from fastmcp.server.auth.providers.jwt import RSAKeyPair
from jwt.algorithms import RSAAlgorithm

from avk_agents.config import RemoteMCP, Settings
from avk_agents.jobs.limits import Limits
from avk_agents.mcp_servers.scopes import TOOL_ACCESS
from avk_agents.mcp_servers.valuation_engine.server import build_http_app
from avk_agents.mcp_servers.valuation_engine.service import ValuationEngineService
from avk_agents.schemas.tools import Principal

from .conftest import ServiceFactory, Templates


def test_reviewer_approval_is_bound_to_requester(
    settings: Settings,
    make_service: ServiceFactory,
    demo_templates: Templates,
    caplog: pytest.LogCaptureFixture,
) -> None:
    issuer = "https://issuer.example"
    resource = "https://engine.example/mcp"
    key = RSAKeyPair.generate()
    public = RSAAlgorithm(RSAAlgorithm.SHA256).prepare_key(key.public_key)
    jwks = settings.home / "jwks.json"
    jwks.write_text(json.dumps({"keys": [RSAAlgorithm.to_jwk(public, as_dict=True)]}))
    config = RemoteMCP(issuer=issuer, jwks=str(jwks), audiences={"engine": resource})
    settings = replace(settings, remote_mcp=config)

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

    def mint(user: str, role: str, scope: str, products: list[str] | None = None) -> str:
        return key.create_token(
            subject=user,
            issuer=issuer,
            audience=resource,
            scopes=[scope],
            additional_claims={"role": role, "products": products, "legal_entities": None},
        )

    alice = mint("alícia", "requester", "avk:compute")
    bob = mint("bob", "requester", "avk:compute")
    reviewer = mint("reviewer", "reviewer", "avk:approve")
    approver_without_role = mint("bob", "requester", "avk:approve")
    reader = mint("reader", "reviewer", "avk:read")
    narrowed = mint("reviewer", "reviewer", "avk:read", ["UNIT_LINKED"])
    args = {
        "spec": {
            "template_id": demo_templates.opening("TERM"),
            "run_type": "Valuation",
            "product": "TERM",
        },
        "purpose": "cold opening run",
    }

    async def exercise() -> None:
        app = build_http_app(settings, resource=resource, service_factory=factory)
        async with (
            app.lifespan(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client,
        ):

            async def rpc(
                signed: str, method: str, params: dict[str, Any] | None = None
            ) -> httpx.Response:
                return await client.post(
                    resource,
                    headers={
                        "Authorization": f"Bearer {signed}",
                        "Accept": "application/json, text/event-stream",
                    },
                    json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                )

            async def call(signed: str, name: str, arguments: dict[str, Any]) -> httpx.Response:
                return await rpc(signed, "tools/call", {"name": name, "arguments": arguments})

            tool_list = await rpc(reader, "tools/list")
            assert {t["name"] for t in tool_list.json()["result"]["tools"]} == set(
                TOOL_ACCESS["engine"]
            )
            for name, rule in TOOL_ACCESS["engine"].items():
                if rule.scope == "avk:read":
                    continue
                denial = await call(reader, name, {})
                assert denial.status_code == 403
                assert f'scope="{rule.scope}"' in denial.headers["WWW-Authenticate"]

            missing = await call(alice, "submit_run", args)
            waiting = missing.json()["result"]["structuredContent"]
            assert waiting["state"] == "awaiting_approval"
            job_args = {"job_id": waiting["job_id"]}
            visible = await call(reader, "get_job", job_args)
            hidden = await call(narrowed, "get_job", job_args)
            assert visible.json()["result"]["structuredContent"]["job_id"] == waiting["job_id"]
            assert hidden.json()["result"]["structuredContent"]["code"] == "not_found"
            approval_args = {"spec_sha256": waiting["spec_sha256"], "decision": "approve"}
            denied = await call(approver_without_role, "issue_approval", approval_args)
            assert denied.status_code == 403
            issued = await call(reviewer, "issue_approval", approval_args)
            record = issued.json()["result"]["structuredContent"]
            assert record["decided_by"] == "reviewer"
            approval = record["approval_token"]
            approved_args = {**args, "approval_token": approval}
            refused = await call(bob, "submit_run", approved_args)
            assert refused.json()["result"]["structuredContent"]["state"] == "awaiting_approval"
            assert "approval token is for another user" in caplog.text
            assert approval not in caplog.text
            accepted = await call(alice, "submit_run", approved_args)
            assert accepted.json()["result"]["structuredContent"]["state"] == "queued"

    asyncio.run(exercise())
