from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_db, require_scope
from app.api.schemas.common import envelope, iso
from app.config.settings import Settings, get_settings
from app.integration.webhook_keys import WebhookKeyService
from app.storage.models import AuditLog, WebhookKey

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.get("/webhook-keys")
def list_webhook_keys(
    request: Request,
    principal: Principal = Depends(require_scope("admin")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = list(
        db.scalars(
            select(WebhookKey)
            .where(WebhookKey.tenant_id == principal.tenant_id)
            .order_by(WebhookKey.created_at.desc())
        )
    )
    return envelope(
        request,
        [
            {
                "keyId": row.key_id,
                "status": row.status,
                "overlapUntil": iso(row.overlap_until),
                "createdAt": iso(row.created_at),
                "retiredAt": iso(row.retired_at),
            }
            for row in rows
        ],
    )


@router.post("/webhook-keys/rotate", status_code=201)
def rotate_webhook_key(
    request: Request,
    principal: Principal = Depends(require_scope("admin")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    service = WebhookKeyService(settings)
    key_id, secret, overlap_until = service.rotate(db, principal.tenant_id)
    db.add(
        AuditLog(
            tenant_id=principal.tenant_id,
            actor=principal.tenant_id,
            action="webhook_key.rotate",
            resource=key_id,
            detail_json={"overlapUntil": overlap_until.isoformat()},
        )
    )
    db.commit()
    return envelope(
        request,
        {
            "keyId": key_id,
            "secret": secret,
            "overlapUntil": overlap_until.isoformat(),
        },
    )
