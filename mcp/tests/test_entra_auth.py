"""Optional Entra ID sign-in on the hosted app: off by default, and when on,
only valid tokens from the configured tenant, for this API, with the scope."""

from __future__ import annotations

import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from eidolum_mcp.client import EidolumClient
from eidolum_mcp.entra_auth import EntraConfig, EntraTokenVerifier, config_from_env
from eidolum_mcp.http_app import create_app

from .test_tools import FakeAPI

TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
CFG = EntraConfig(
    tenant_id=TENANT,
    audience=f"api://{CLIENT_ID}",
    required_scope="mcp.read",
    public_url="https://mcp.test/mcp",
)
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)

HEADERS = {
    "content-type": "application/json",
    "accept": "application/json, text/event-stream",
    "mcp-protocol-version": "2025-06-18",
}


def _token(key=KEY, **overrides) -> str:
    now = int(time.time())
    claims = {
        "iss": f"https://login.microsoftonline.com/{TENANT}/v2.0",
        "aud": f"api://{CLIENT_ID}",
        "tid": TENANT,
        "scp": "mcp.read",
        "azp": "copilot-studio-client",
        "oid": "user-1",
        "iat": now,
        "exp": now + 600,
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256")


def _verifier() -> EntraTokenVerifier:
    return EntraTokenVerifier(CFG, resolve_key=lambda _t: KEY.public_key())


async def test_valid_token_accepted():
    tok = await _verifier().verify_token(_token())
    assert tok is not None
    assert tok.scopes == ["mcp.read"]
    assert tok.client_id == "copilot-studio-client"
    assert tok.subject == "user-1"


@pytest.mark.parametrize(
    "overrides",
    [
        {"exp": int(time.time()) - 3600},  # expired
        {"aud": "api://someone-else"},  # token for another API
        {"iss": "https://login.microsoftonline.com/other-tenant/v2.0"},
        {"tid": "other-tenant"},
        {"scp": "User.Read"},  # signed in, but not granted this API's scope
    ],
)
async def test_bad_claims_rejected(overrides):
    assert await _verifier().verify_token(_token(**overrides)) is None


async def test_wrong_signature_rejected():
    assert await _verifier().verify_token(_token(key=OTHER_KEY)) is None


async def test_v1_issuer_and_app_role_accepted():
    tok = await _verifier().verify_token(
        _token(iss=f"https://sts.windows.net/{TENANT}/", scp=None, roles=["mcp.read"])
    )
    assert tok is not None


def test_config_off_by_default_and_fails_closed():
    assert config_from_env({}) is None
    with pytest.raises(RuntimeError):
        config_from_env({"EIDOLUM_MCP_AUTH": "entra", "ENTRA_TENANT_ID": TENANT})
    cfg = config_from_env({
        "EIDOLUM_MCP_AUTH": "entra",
        "ENTRA_TENANT_ID": TENANT,
        "ENTRA_AUDIENCE": CLIENT_ID,
        "EIDOLUM_MCP_PUBLIC_URL": "https://x.test/mcp",
    })
    assert cfg is not None and cfg.required_scope == "mcp.read"
    assert f"api://{CLIENT_ID}" in cfg.audiences


async def test_hosted_app_requires_token_when_entra_on():
    api = FakeAPI({"/api/mcp/usage": (204, None)})
    shared = EidolumClient(
        base_url="https://api.test", transport=httpx.MockTransport(api.handler)
    )
    app = create_app(
        client_factory=lambda: shared,
        report_usage=False,
        entra=CFG,
        resolve_key=lambda _t: KEY.public_key(),
    )
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        r = await http.post("/mcp", json=body, headers=HEADERS)
        assert r.status_code == 401
        assert "resource_metadata" in r.headers.get("www-authenticate", "")

        meta = (await http.get("/.well-known/oauth-protected-resource/mcp")).json()
        assert meta["authorization_servers"] == [
            f"https://login.microsoftonline.com/{TENANT}/v2.0"
        ]

        bad = await http.post(
            "/mcp", json=body, headers={**HEADERS, "authorization": f"Bearer {_token(scp='User.Read')}"}
        )
        assert bad.status_code in (401, 403)

        ok = await http.post(
            "/mcp", json=body, headers={**HEADERS, "authorization": f"Bearer {_token()}"}
        )
        assert ok.status_code == 200, ok.text
        assert any(t["name"] == "eidolum_get_forecaster" for t in ok.json()["result"]["tools"])

        # Landing page and health check stay public.
        assert (await http.get("/healthz")).status_code == 200
    await shared.aclose()
