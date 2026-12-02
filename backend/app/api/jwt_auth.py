"""与 wgh-rag-system 本地会话凭证（HS256）互通的签发与校验。

对齐对象：wgh-rag-system `rag-auth` 的 `LocalTokenService`：

- 算法固定 HS256；密钥为 `wgh.auth.local.jwt-secret`
  （环境变量 `WGH_AUTH_LOCAL_JWT_SECRET`，至少 32 字节）；
- 必带 `iss` / `aud`（默认 `wgh-local`）、`tokenType=local`、`exp`；
- 身份 claim：`sub`（用户名）、`userId`、`roles`、`pv`（口令版本）、`tenantId`。

本模块只做签名校验与 claim 映射，密钥全部来自配置，不硬编码；
`parse_only` 仍是独立的 dev 显式开关，且生产禁用。
"""

from __future__ import annotations

import json
import time
from typing import Any

import jwt as pyjwt

from app.api.errors import Unauthorized
from app.config.settings import Settings

JWT_ALGORITHM = "HS256"
TOKEN_TYPE_LOCAL = "local"

# wgh-rag-system 的 role_code → 本系统 scope；可用 AUTH_ROLE_SCOPES_JSON 覆盖
DEFAULT_ROLE_SCOPES: dict[str, frozenset[str]] = {
    "admin": frozenset({"tasks:read", "tasks:write", "videos:delete", "admin"}),
    "editor": frozenset({"tasks:read", "tasks:write"}),
    "viewer": frozenset({"tasks:read"}),
}


def _secret(settings: Settings) -> str:
    secret = settings.auth_jwt_secret
    if len(secret.encode("utf-8")) < 32:
        raise Unauthorized("JWT secret is not configured")
    return secret


def _role_scope_map(settings: Settings) -> dict[str, frozenset[str]]:
    if not settings.auth_role_scopes_json.strip():
        return DEFAULT_ROLE_SCOPES
    raw = json.loads(settings.auth_role_scopes_json)
    if not isinstance(raw, dict):
        raise ValueError("AUTH_ROLE_SCOPES_JSON must be a JSON object")
    mapping: dict[str, frozenset[str]] = {}
    for role, scopes in raw.items():
        if not isinstance(scopes, list):
            raise ValueError(f"scopes of role {role!r} must be a list")
        mapping[str(role).lower()] = frozenset(str(scope) for scope in scopes)
    return mapping


def _as_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [item for item in value.replace(",", " ").split() if item]
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value]
    return []


def scopes_from_claims(claims: dict[str, Any], settings: Settings) -> frozenset[str]:
    """scope 直接取 `scopes`/`scope` claim，并按 `roles` 映射补全。"""
    scopes: set[str] = set(_as_list(claims.get("scopes") or claims.get("scope")))
    mapping = _role_scope_map(settings)
    for role in _as_list(claims.get("roles")):
        scopes.update(mapping.get(role.lower(), frozenset()))
    return frozenset(scopes)


def verify_wgh_token(token: str, settings: Settings) -> dict[str, Any]:
    """校验 wgh-rag-system 本地会话凭证，返回 claims；失败抛 Unauthorized。"""
    try:
        claims = pyjwt.decode(
            token,
            _secret(settings),
            algorithms=[JWT_ALGORITHM],
            audience=settings.auth_jwt_audience or None,
            issuer=settings.auth_jwt_issuer or None,
            leeway=max(0, settings.auth_jwt_clock_skew_seconds),
            options={"require": ["exp", "iat"]},
        )
    except pyjwt.ExpiredSignatureError as exc:
        raise Unauthorized("JWT expired") from exc
    except pyjwt.InvalidAudienceError as exc:
        raise Unauthorized("JWT audience mismatch") from exc
    except pyjwt.InvalidIssuerError as exc:
        raise Unauthorized("JWT issuer mismatch") from exc
    except pyjwt.PyJWTError as exc:
        raise Unauthorized("invalid JWT") from exc
    if claims.get("tokenType") != TOKEN_TYPE_LOCAL:
        raise Unauthorized("JWT tokenType must be local")
    return claims


def issue_wgh_token(
    *,
    settings: Settings,
    subject: str,
    user_id: int,
    roles: list[str],
    tenant_id: str,
    password_version: int = 1,
    ttl_seconds: int | None = None,
) -> str:
    """按 wgh-rag-system 结构签发 HS256 凭证（供本系统服务间调用对方接口）。"""
    now = int(time.time())
    ttl = max(60, ttl_seconds or settings.auth_jwt_ttl_seconds)
    claims: dict[str, Any] = {
        "iss": settings.auth_jwt_issuer,
        "aud": [settings.auth_jwt_audience],
        "sub": subject,
        "userId": int(user_id),
        "roles": list(roles),
        "pv": int(password_version),
        "tenantId": tenant_id,
        "tokenType": TOKEN_TYPE_LOCAL,
        "iat": now,
        "exp": now + ttl,
    }
    return pyjwt.encode(claims, _secret(settings), algorithm=JWT_ALGORITHM)
