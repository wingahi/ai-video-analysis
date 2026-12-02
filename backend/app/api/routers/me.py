from __future__ import annotations

import hashlib
from typing import Any

from fastapi import APIRouter, Depends, Request

from app.api.deps import Principal, get_principal
from app.api.schemas.common import envelope

router = APIRouter(prefix="/api/v1", tags=["auth"])


@router.get("/me")
def get_me(
    request: Request,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    token_id = "tok_" + hashlib.sha256(principal.token.encode()).hexdigest()[:12]
    return envelope(
        request,
        {
            "tenantId": principal.tenant_id,
            "tokenId": token_id,
            "scopes": sorted(principal.scopes),
        },
    )
