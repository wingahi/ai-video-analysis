from __future__ import annotations

import base64
import json
import secrets
from dataclasses import dataclass, field

from fastapi import Depends, Header

from app.api.errors import Forbidden, Unauthorized
from app.api.jwt_auth import scopes_from_claims, verify_wgh_token
from app.config.settings import Settings, get_settings
from app.storage.db import get_session


@dataclass(frozen=True)
class Principal:
    token: str = field(repr=False)
    tenant_id: str
    scopes: frozenset[str] = frozenset()

    def has_scope(self, scope: str) -> bool:
        return "admin" in self.scopes or scope in self.scopes


def _decode_jwt_payload(token: str) -> dict:
    """仅解析 JWT payload；不验签、不校验过期，仅限 dev/test 的 parse_only 模式。"""
    parts = token.split(".")
    if len(parts) != 3:
        raise Unauthorized("invalid JWT")
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
    except Exception as exc:  # noqa: BLE001
        raise Unauthorized("invalid JWT payload") from exc
    if not isinstance(claims, dict):
        raise Unauthorized("invalid JWT payload")
    return claims


def _principal_from_claims(token: str, claims: dict, settings: Settings) -> Principal:
    tenant = claims.get("tenant") or claims.get("tenant_id") or claims.get("tenantId")
    scopes = scopes_from_claims(claims, settings)
    if not tenant:
        raise Unauthorized("JWT is missing tenant claim")
    return Principal(token=token, tenant_id=str(tenant), scopes=scopes)


def authenticate(token: str, settings: Settings) -> Principal:
    mode = settings.auth_token_mode.strip().lower()
    if mode == "parse_only":
        return _principal_from_claims(token, _decode_jwt_payload(token), settings)
    if mode == "jwt":
        return _principal_from_claims(token, verify_wgh_token(token, settings), settings)
    registry = settings.api_tokens
    for candidate, item in registry.items():
        if secrets.compare_digest(candidate.encode(), token.encode()):
            return Principal(
                token=token,
                tenant_id=str(item["tenant_id"]),
                scopes=frozenset(item["scopes"]),
            )
    raise Unauthorized()


def get_principal(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> Principal:
    if not authorization or not authorization.startswith("Bearer "):
        raise Unauthorized()
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise Unauthorized()
    return authenticate(token, settings)


def require_scope(scope: str):
    def _dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if not principal.has_scope(scope):
            raise Forbidden(scope)
        return principal

    return _dependency


# get_session is a generator dependency that commits or rolls back on exit
get_db = get_session