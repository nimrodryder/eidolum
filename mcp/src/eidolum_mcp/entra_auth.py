"""Optional sign-in for the hosted connector with Microsoft Entra ID (OAuth 2.0).

Off by default: the public connector stays open, as the tools are read-only.
A deployment turns it on with environment variables, so an organisation can
run its own copy that only its signed-in users (or its Copilot Studio agents)
can call:

    EIDOLUM_MCP_AUTH=entra
    ENTRA_TENANT_ID=<directory (tenant) id>
    ENTRA_AUDIENCE=<application id URI or client id of the API app registration>
    ENTRA_REQUIRED_SCOPE=<delegated scope, default "mcp.read">
    EIDOLUM_MCP_PUBLIC_URL=<https://host/mcp, used in the OAuth metadata>

The server is only a resource server: Entra issues the tokens and this module
checks them (signature against the tenant's published keys, issuer, audience,
expiry, scope). Clients find the authorization server through the standard
protected-resource metadata at /.well-known/oauth-protected-resource/mcp.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import jwt
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings

LOGIN = "https://login.microsoftonline.com"
DEFAULT_SCOPE = "mcp.read"

# Finds the public key that signed a token. Production fetches the tenant's
# JWKS; tests pass a function that returns a local key.
KeyResolver = Callable[[str], Any]


@dataclass(frozen=True)
class EntraConfig:
    tenant_id: str
    audience: str
    required_scope: str
    public_url: str

    @property
    def issuers(self) -> tuple[str, str]:
        # v2.0 tokens and v1.0 tokens (the default for many API registrations).
        return (
            f"{LOGIN}/{self.tenant_id}/v2.0",
            f"https://sts.windows.net/{self.tenant_id}/",
        )

    @property
    def audiences(self) -> list[str]:
        # Entra puts either the client id or the application id URI in "aud",
        # depending on the token version; accept the configured one and the
        # api://<client id> form of it.
        auds = [self.audience]
        if not self.audience.startswith("api://"):
            auds.append(f"api://{self.audience}")
        return auds


def config_from_env(env: Mapping[str, str] | None = None) -> EntraConfig | None:
    """Return the Entra settings if EIDOLUM_MCP_AUTH=entra, else None (open)."""
    env = os.environ if env is None else env
    if env.get("EIDOLUM_MCP_AUTH", "").strip().lower() != "entra":
        return None
    missing = [
        k for k in ("ENTRA_TENANT_ID", "ENTRA_AUDIENCE", "EIDOLUM_MCP_PUBLIC_URL")
        if not env.get(k, "").strip()
    ]
    if missing:
        # Fail closed: a deployment that asked for sign-in must not start open.
        raise RuntimeError(f"EIDOLUM_MCP_AUTH=entra needs {', '.join(missing)}")
    return EntraConfig(
        tenant_id=env["ENTRA_TENANT_ID"].strip(),
        audience=env["ENTRA_AUDIENCE"].strip(),
        required_scope=env.get("ENTRA_REQUIRED_SCOPE", DEFAULT_SCOPE).strip() or DEFAULT_SCOPE,
        public_url=env["EIDOLUM_MCP_PUBLIC_URL"].strip(),
    )


def auth_settings(cfg: EntraConfig) -> AuthSettings:
    return AuthSettings(
        issuer_url=f"{LOGIN}/{cfg.tenant_id}/v2.0",
        resource_server_url=cfg.public_url,
        required_scopes=[cfg.required_scope],
        # The verifier checks the audience itself (Entra's "aud" is the API's
        # client id / app id URI, not the server URL).
        validate_token_resource=False,
    )


def jwks_resolver(tenant_id: str) -> KeyResolver:
    client = jwt.PyJWKClient(
        f"{LOGIN}/{tenant_id}/discovery/v2.0/keys", cache_keys=True, lifespan=3600
    )
    return lambda token: client.get_signing_key_from_jwt(token).key


class EntraTokenVerifier:
    """Checks Entra-issued bearer tokens for the MCP SDK's auth middleware."""

    def __init__(self, cfg: EntraConfig, resolve_key: KeyResolver | None = None):
        self.cfg = cfg
        self._resolve_key = resolve_key or jwks_resolver(cfg.tenant_id)

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            # Key lookup may hit the network the first time: keep it off the loop.
            key = await asyncio.to_thread(self._resolve_key, token)
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self.cfg.audiences,
                options={"require": ["exp", "iat", "iss", "aud"]},
                leeway=60,
            )
        except Exception:  # bad signature, expired, wrong audience, no key...
            return None
        if claims.get("iss") not in self.cfg.issuers:
            return None
        if claims.get("tid") not in (None, self.cfg.tenant_id):
            return None
        # Delegated tokens carry "scp" (space separated); app-only tokens carry "roles".
        scopes = str(claims.get("scp", "")).split() + list(claims.get("roles", []) or [])
        if self.cfg.required_scope not in scopes:
            return None
        return AccessToken(
            token=token,
            client_id=str(claims.get("azp") or claims.get("appid") or ""),
            scopes=scopes,
            expires_at=int(claims["exp"]),
            resource=self.cfg.public_url,
            subject=claims.get("oid") or claims.get("sub"),
            claims={"iss": claims["iss"], "tid": claims.get("tid")},
        )
