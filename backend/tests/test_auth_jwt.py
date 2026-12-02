"""wgh-rag-system 会话凭证互通测试（HS256，claim 结构与对方 LocalTokenService 对齐）。"""

from __future__ import annotations

import time

import jwt as pyjwt
import pytest

from app.api.deps import authenticate
from app.api.errors import Unauthorized
from app.api.jwt_auth import issue_wgh_token
from app.config.settings import Settings

SECRET = "test-shared-secret-0123456789abcdef"  # 37 字节，满足 >=32


def _settings(**overrides) -> Settings:
    base = {
        "app_env": "dev",
        "auth_token_mode": "jwt",
        "auth_jwt_secret": SECRET,
    }
    base.update(overrides)
    return Settings(**base)


def _token(settings: Settings, **claims) -> str:
    now = int(time.time())
    payload = {
        "iss": settings.auth_jwt_issuer,
        "aud": [settings.auth_jwt_audience],
        "sub": "admin",
        "userId": 16,
        "roles": ["admin"],
        "pv": 1,
        "tenantId": "default",
        "tokenType": "local",
        "iat": now,
        "exp": now + 600,
    }
    payload.update(claims)
    return pyjwt.encode(payload, settings.auth_jwt_secret, algorithm="HS256")


def test_accepts_wgh_token_and_maps_roles() -> None:
    settings = _settings()
    principal = authenticate(_token(settings), settings)
    assert principal.tenant_id == "default"
    assert principal.has_scope("tasks:read")
    assert principal.has_scope("tasks:write")
    assert principal.has_scope("admin")


def test_viewer_role_is_read_only() -> None:
    settings = _settings()
    principal = authenticate(_token(settings, roles=["viewer"]), settings)
    assert principal.has_scope("tasks:read")
    assert not principal.has_scope("tasks:write")


def test_rejects_expired_token() -> None:
    settings = _settings()
    now = int(time.time())
    token = _token(settings, iat=now - 3600, exp=now - 1800)
    with pytest.raises(Unauthorized):
        authenticate(token, settings)


def test_rejects_wrong_secret() -> None:
    settings = _settings()
    token = _token(settings)
    other = _settings(auth_jwt_secret="x" * 40)
    with pytest.raises(Unauthorized):
        authenticate(token, other)


def test_rejects_wrong_issuer_and_token_type() -> None:
    settings = _settings()
    with pytest.raises(Unauthorized):
        authenticate(_token(settings, iss="other-issuer"), settings)
    with pytest.raises(Unauthorized):
        authenticate(_token(settings, tokenType="oidc"), settings)


def test_issued_token_matches_wgh_structure() -> None:
    settings = _settings()
    token = issue_wgh_token(
        settings=settings,
        subject="admin",
        user_id=16,
        roles=["editor"],
        tenant_id="default",
    )
    claims = pyjwt.decode(
        token,
        SECRET,
        algorithms=["HS256"],
        audience=settings.auth_jwt_audience,
        issuer=settings.auth_jwt_issuer,
    )
    assert claims["tokenType"] == "local"
    assert claims["userId"] == 16
    assert claims["tenantId"] == "default"
    assert claims["roles"] == ["editor"]
    principal = authenticate(token, settings)
    assert principal.has_scope("tasks:write")
    assert not principal.has_scope("admin")


def test_jwt_mode_requires_secret() -> None:
    with pytest.raises(ValueError):
        Settings(app_env="dev", auth_token_mode="jwt", auth_jwt_secret="short")


def test_role_scopes_can_be_overridden() -> None:
    settings = _settings(auth_role_scopes_json='{"admin": ["tasks:read"]}')
    principal = authenticate(_token(settings, roles=["admin"]), settings)
    assert principal.scopes == frozenset({"tasks:read"})


def test_parse_only_remains_explicit_dev_switch() -> None:
    signer = _settings()
    token = _token(signer, roles=["viewer"])
    parse_only = Settings(app_env="dev", auth_token_mode="parse_only", auth_jwt_secret="")
    principal = authenticate(token, parse_only)
    assert principal.tenant_id == "default"
    assert principal.has_scope("tasks:read")
