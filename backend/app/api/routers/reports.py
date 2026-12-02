from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_db, require_scope
from app.api.errors import AppError
from app.api.schemas.common import envelope
from app.api.schemas.report import EvidenceUrlIn
from app.config.settings import Settings, get_settings
from app.integration.object_store import get_object_store
from app.orchestrator.task_service import get_task
from app.report.render import render_html, render_pdf
from app.storage.models import Report

router = APIRouter(prefix="/api/v1", tags=["reports"])


@router.get("/tasks/{task_id}/report")
def get_report(
    request: Request,
    task_id: str,
    format: str = Query(default="json", pattern="^(json|html|pdf)$"),
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
):
    task = get_task(db, principal.tenant_id, task_id)
    if task.status != "COMPLETED":
        raise AppError("REPORT_NOT_READY", "report is not ready", status_code=409)
    report = db.scalar(select(Report).where(Report.task_id == task.id))
    if report is None:
        raise AppError("REPORT_NOT_READY", "report is not ready", status_code=409)
    if format == "html":
        return HTMLResponse(render_html(report.payload_json))
    if format == "pdf":
        pdf = render_pdf(render_html(report.payload_json))
        return Response(
            content=pdf,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{task.id}.pdf"'},
        )
    return envelope(request, report.payload_json)


@router.post("/evidence/url")
def evidence_urls(
    request: Request,
    payload: EvidenceUrlIn,
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    get_task(db, principal.tenant_id, payload.taskId)
    store = get_object_store()
    prefix = f"tasks/{payload.taskId}/"
    expires_at = datetime.now(UTC) + timedelta(seconds=settings.evidence_url_ttl_seconds)
    items = []
    for key in payload.objectKeys:
        if not key.startswith(prefix) or not store.exists(key):
            raise AppError("EVIDENCE_NOT_FOUND", "evidence object not found", status_code=404)
        items.append(
            {
                "key": key,
                "url": store.presign_get(key, settings.evidence_url_ttl_seconds),
                "expiresAt": expires_at.isoformat(),
            }
        )
    return envelope(request, {"items": items, "expiresAt": expires_at.isoformat()})
