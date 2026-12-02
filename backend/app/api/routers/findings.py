from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_db, require_scope
from app.api.errors import AppError
from app.api.schemas.common import envelope, iso
from app.api.schemas.review import ReviewIn
from app.orchestrator.task_service import get_task
from app.storage.models import AuditLog, Finding

router = APIRouter(prefix="/api/v1/tasks", tags=["findings"])

_DECISION_MAP = {"CONFIRM": "CONFIRMED", "OVERTURN": "OVERTURNED", "UNCERTAIN": "UNCERTAIN"}


def finding_view(item: Finding) -> dict[str, Any]:
    return {
        "findingId": item.id,
        "personId": item.person_id,
        "category": item.category,
        "subCategory": item.sub_category,
        "severity": item.severity,
        "confidence": float(item.confidence),
        "agreement": float(item.agreement) if item.agreement is not None else None,
        "startMs": item.start_ms,
        "endMs": item.end_ms,
        "explanation": item.explanation,
        "ruleRefs": item.rule_refs_json or [],
        "humanDecision": item.human_decision,
        "humanReason": item.human_reason,
        "reviewedAt": iso(item.reviewed_at),
    }


@router.get("/{task_id}/findings")
def list_findings(
    request: Request,
    task_id: str,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    human_decision: str | None = Query(default=None, alias="humanDecision"),
    severity: str | None = Query(default=None),
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    task = get_task(db, principal.tenant_id, task_id)
    conditions = [Finding.task_id == task.id]
    if human_decision:
        if human_decision == "PENDING":
            conditions.append(Finding.human_decision.is_(None))
        elif human_decision in {"CONFIRMED", "OVERTURNED", "UNCERTAIN"}:
            conditions.append(Finding.human_decision == human_decision)
        else:
            raise AppError(
                "INVALID_REQUEST",
                "humanDecision must be PENDING/CONFIRMED/OVERTURNED/UNCERTAIN",
            )
    if severity:
        conditions.append(Finding.severity == severity.upper())
    total = db.scalar(select(func.count()).select_from(Finding).where(*conditions)) or 0
    rows = list(
        db.scalars(
            select(Finding)
            .where(*conditions)
            .order_by(Finding.start_ms.asc(), Finding.id.asc())
            .offset((page - 1) * size)
            .limit(size)
        )
    )
    return envelope(
        request,
        {
            "items": [{**finding_view(item), "taskId": task.id} for item in rows],
            "total": total,
            "page": page,
            "size": size,
        },
    )


@router.patch("/{task_id}/findings/{finding_id}")
def review_finding(
    request: Request,
    task_id: str,
    finding_id: str,
    payload: ReviewIn,
    principal: Principal = Depends(require_scope("tasks:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    task = get_task(db, principal.tenant_id, task_id)
    finding = db.scalar(
        select(Finding).where(Finding.id == finding_id, Finding.task_id == task.id)
    )
    if finding is None:
        raise AppError("NOT_FOUND", "finding not found", status_code=404)
    finding.human_decision = _DECISION_MAP[payload.decision]
    finding.human_reason = payload.reason
    finding.reviewed_at = datetime.now(UTC)
    db.add(
        AuditLog(
            tenant_id=principal.tenant_id,
            actor=principal.tenant_id,
            action="finding.review",
            resource=finding.id,
            detail_json={
                "taskId": task.id,
                "decision": finding.human_decision,
                "reason": payload.reason,
            },
        )
    )
    db.commit()
    return envelope(request, finding_view(finding))
