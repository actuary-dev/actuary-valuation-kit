"""HTTP resource-server contract over an in-process transport (plan 6.0, 12 and 15)."""

import asyncio
import json
from dataclasses import replace
from pathlib import Path

import httpx
import jwt
import pytest
from fastmcp.server.auth.providers.jwt import RSAKeyPair
from jwt.algorithms import RSAAlgorithm

from avk_agents.agents.fixtures.world import DemoWorld
from avk_agents.catalog.run_store import RunStore
from avk_agents.config import Settings
from avk_agents.mcp_servers.actuarial_data import server

ISSUER = "https://issuer.example"
RESOURCE = "https://data.example/tools"
METADATA = "/.well-known/oauth-protected-resource"


@pytest.fixture
def keys() -> RSAKeyPair:
    return RSAKeyPair.generate()


DROP = object()  # an override that leaves the claim out


def token(keys: RSAKeyPair, **overrides: object) -> str:
    claims = {
        "role": "requester",
        "products": ["TERM"],
        "legal_entities": None,
        **overrides,
    }
    claims = {name: value for name, value in claims.items() if value is not DROP}
    return keys.create_token(
        subject="alice",
        issuer=ISSUER,
        audience=RESOURCE,
        scopes=["avk:read"],
        additional_claims=claims,
    )


@pytest.fixture
def app_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, keys: RSAKeyPair) -> Settings:
    jwks = tmp_path / "jwks.json"
    public = RSAAlgorithm(RSAAlgorithm.SHA256).prepare_key(keys.public_key)
    jwks.write_text(json.dumps({"keys": [RSAAlgorithm.to_jwk(public, as_dict=True)]}))
    monkeypatch.setenv("AVK_AGENTS_AUTH_ISSUER", ISSUER)
    monkeypatch.setenv("AVK_AGENTS_AUTH_JWKS", str(jwks))
    monkeypatch.setenv("AVK_AGENTS_AUTH_AUDIENCE_DATA", RESOURCE)
    monkeypatch.setenv("AVK_AGENTS_MCP_DATA_URL", RESOURCE)
    return replace(Settings.from_env(tmp_path), model_provider="offline")


@pytest.mark.parametrize(
    "failure",
    [
        "missing",
        "expired",
        "not_yet_valid",
        "audience",
        "issuer",
        "signature",
        "hs256",
        "alg_none",
        "missing_exp",
        "claims",
        "missing_entitlement",
        "unknown_role",
    ],
)
def test_invalid_bearer_is_challenged(
    failure: str, app_settings: Settings, keys: RSAKeyPair
) -> None:
    overrides: dict[str, dict[str, object]] = {
        "expired": {"exp": 1},
        "not_yet_valid": {"nbf": 4_102_444_800},  # 2100-01-01
        "audience": {"aud": "https://engine.example/tools"},
        "issuer": {"iss": "https://other.example"},
        "missing_exp": {"exp": None},
        "claims": {"products": "TERM"},
        "missing_entitlement": {"legal_entities": DROP},  # never read as "every entity"
        "unknown_role": {"role": "superuser"},
    }
    signed = token(
        RSAKeyPair.generate() if failure == "signature" else keys, **overrides.get(failure, {})
    )
    if failure in ("hs256", "alg_none"):  # the same claims under a non-RS256 algorithm
        claims = jwt.decode(signed, options={"verify_signature": False})
        if failure == "hs256":
            signed = jwt.encode(claims, "a shared secret of 32 bytes or more", algorithm="HS256")
        else:
            signed = jwt.encode(claims, None, algorithm="none")

    async def exercise() -> None:
        app = server.build_http_app(app_settings, path="/tools")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
            headers = {} if failure == "missing" else {"Authorization": f"Bearer {signed}"}
            response = await client.post(RESOURCE, headers=headers)
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"].startswith("Bearer ")
        assert f"https://data.example{METADATA}/tools" in response.headers["WWW-Authenticate"]
        assert signed not in response.text

    asyncio.run(exercise())


def test_metadata_is_public(app_settings: Settings) -> None:
    async def exercise() -> None:
        app = server.build_http_app(app_settings, path="/tools")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://data.example"
        ) as client:
            for path in (METADATA, f"{METADATA}/tools"):
                response = await client.get(path)
                assert response.status_code == 200
                assert response.json()["resource"] == RESOURCE
                assert response.json()["authorization_servers"] == [ISSUER]
                assert response.json()["scopes_supported"] == ["avk:read"]

    asyncio.run(exercise())


def test_scope_gate_and_concurrent_entitlements(
    app_settings: Settings, keys: RSAKeyPair, monkeypatch: pytest.MonkeyPatch
) -> None:
    demo_runs = {ref.run_id: ref for ref in DemoWorld().list_runs()}
    monkeypatch.setattr(RunStore, "run_ids", lambda self: sorted(demo_runs))
    monkeypatch.setattr(RunStore, "ref", lambda self, run_id: demo_runs[run_id])

    async def exercise() -> None:
        app = server.build_http_app(app_settings, path="/tools")
        async with (
            app.lifespan(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client,
        ):

            async def listing(signed: str, tool: str = "list_measures") -> httpx.Response:
                return await client.post(
                    RESOURCE,
                    headers={
                        "Authorization": f"Bearer {signed}",
                        "Accept": "application/json, text/event-stream",
                    },
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": tool, "arguments": {}},
                    },
                )

            denied = await listing(token(keys, scope="avk:compute"))
            assert denied.status_code == 403
            assert denied.json() == {"error": "insufficient_scope"}
            assert 'scope="avk:read"' in denied.headers["WWW-Authenticate"]
            alice = token(keys)
            bob = token(keys, sub="bob", products=["UNIT_LINKED"])
            # The second Alice token has different entitlements for the same subject.
            narrowed = token(keys, products=[])
            calls = [(alice, {"TERM"}), (bob, {"UNIT_LINKED"}), (narrowed, set())] * 3
            results = await asyncio.gather(*(listing(signed) for signed, _ in calls))
            for response, (_, products) in zip(results, calls, strict=True):
                assert response.status_code == 200
                rows = response.json()["result"]["structuredContent"]["result"]
                assert {row["product"] for row in rows} == products
            full = await listing(token(keys, products=["UNIT_LINKED"]), "list_runs")
            restricted = await listing(
                token(keys, products=["UNIT_LINKED"], legal_entities=["pilgrim"]), "list_runs"
            )
            assert full.json()["result"]["structuredContent"]["result"]
            assert restricted.json()["result"]["structuredContent"]["result"] == []

    asyncio.run(exercise())
