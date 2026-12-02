from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_db, require_scope
from app.api.errors import AppError
from app.api.schemas.common import envelope, iso
from app.config.constants import DIMENSIONS
from app.config.settings import Settings, get_settings
from app.orchestrator.task_service import get_task
from app.report.calibration import (
    CalibrationError,
    SampleVector,
    config_to_json,
    fit_calibration,
)
from app.storage.ids import new_id
from app.storage.models import CalibrationRun, Report, ScoringSample

router = APIRouter(prefix="/api/v1/scoring", tags=["scoring"])

_GRADES = {"A", "B", "C", "D"}


class SampleIn(BaseModel):
    taskId: str
    evaluator: str = Field(min_length=1, max_length=64)
    overallScore: float = Field(ge=0, le=100)
    grade: str | None = None
    dimensions: dict[str, float] = Field(default_factory=dict)
    notes: str | None = None


class SampleBatchIn(BaseModel):
    samples: list[SampleIn]


def sample_view(item: ScoringSample) -> dict[str, Any]:
    return {
        "sampleId": item.id,
        "taskId": item.task_id,
        "evaluator": item.evaluator,
        "overallScore": float(item.overall_score),
        "grade": item.grade,
        "dimensions": item.dimension_scores or {},
        "notes": item.notes,
        "source": item.source,
        "createdAt": iso(item.created_at),
    }


def calibration_view(item: CalibrationRun) -> dict[str, Any]:
    return {
        "calibrationId": item.id,
        "status": item.status,
        "sampleCount": item.sample_count,
        "metrics": item.metrics_json or {},
        "config": item.config_json or {},
        "createdBy": item.created_by,
        "createdAt": iso(item.created_at),
        "activatedAt": iso(item.activated_at),
    }


def _clean_dimensions(dimensions: dict[str, float]) -> dict[str, float]:
    cleaned: dict[str, float] = {}
    for name, value in dimensions.items():
        if name not in DIMENSIONS:
            raise AppError(
                "VALIDATION_FAILED",
                f"unknown dimension: {name}",
                status_code=422,
                details={"allowed": list(DIMENSIONS)},
            )
        score = float(value)
        if not 0 <= score <= 100:
            raise AppError(
                "VALIDATION_FAILED",
                f"dimension {name} must be within 0..100",
                status_code=422,
            )
        cleaned[name] = round(score, 2)
    return cleaned


def _upsert_sample(
    session: Session, *, tenant_id: str, payload: SampleIn
) -> tuple[ScoringSample, bool]:
    get_task(session, tenant_id, payload.taskId)
    report = session.scalar(select(Report).where(Report.task_id == payload.taskId))
    if report is None:
        raise AppError(
            "SAMPLE_TASK_NOT_READY",
            "task has no report; only completed tasks can be labeled",
            status_code=409,
            details={"taskId": payload.taskId},
        )
    grade = payload.grade.upper() if payload.grade else None
    if grade and grade not in _GRADES:
        raise AppError("VALIDATION_FAILED", "grade must be A/B/C/D", status_code=422)
    dimensions = _clean_dimensions(payload.dimensions)

    existing = session.scalar(
        select(ScoringSample).where(
            ScoringSample.tenant_id == tenant_id,
            ScoringSample.task_id == payload.taskId,
            ScoringSample.evaluator == payload.evaluator,
        )
    )
    if existing is not None:
        existing.overall_score = payload.overallScore
        existing.grade = grade
        existing.dimension_scores = dimensions
        existing.notes = payload.notes
        return existing, False

    sample = ScoringSample(
        id=new_id("sample"),
        tenant_id=tenant_id,
        task_id=payload.taskId,
        evaluator=payload.evaluator,
        overall_score=payload.overallScore,
        grade=grade,
        dimension_scores=dimensions,
        notes=payload.notes,
        source="MANUAL",
    )
    session.add(sample)
    session.flush()
    return sample, True


@router.get("/samples")
def list_samples(
    request: Request,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    task_id: str | None = Query(default=None, alias="taskId"),
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conditions = [ScoringSample.tenant_id == principal.tenant_id]
    if task_id:
        conditions.append(ScoringSample.task_id == task_id)
    total = db.scalar(select(func.count()).select_from(ScoringSample).where(*conditions)) or 0
    rows = list(
        db.scalars(
            select(ScoringSample)
            .where(*conditions)
            .order_by(ScoringSample.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
    )
    return envelope(
        request,
        {"items": [sample_view(item) for item in rows], "total": total, "page": page, "size": size},
    )


@router.post("/samples", status_code=201)
def create_sample(
    request: Request,
    payload: SampleIn,
    principal: Principal = Depends(require_scope("tasks:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    sample, created = _upsert_sample(db, tenant_id=principal.tenant_id, payload=payload)
    return envelope(request, {**sample_view(sample), "created": created})


@router.post("/samples/batch")
def import_samples(
    request: Request,
    payload: SampleBatchIn,
    principal: Principal = Depends(require_scope("tasks:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not payload.samples:
        raise AppError("VALIDATION_FAILED", "samples must not be empty", status_code=422)
    if len(payload.samples) > 500:
        raise AppError("VALIDATION_FAILED", "at most 500 samples per import", status_code=422)

    created = 0
    updated = 0
    errors: list[dict[str, Any]] = []
    for index, item in enumerate(payload.samples):
        try:
            _sample, is_created = _upsert_sample(
                db, tenant_id=principal.tenant_id, payload=item
            )
        except AppError as exc:
            errors.append(
                {
                    "index": index,
                    "taskId": item.taskId,
                    "code": exc.code,
                    "message": exc.message,
                }
            )
            continue
        if is_created:
            created += 1
        else:
            updated += 1
    return envelope(request, {"created": created, "updated": updated, "errors": errors})


@router.delete("/samples/{sample_id}")
def delete_sample(
    request: Request,
    sample_id: str,
    principal: Principal = Depends(require_scope("tasks:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    sample = db.get(ScoringSample, sample_id)
    if sample is None or sample.tenant_id != principal.tenant_id:
        raise AppError("NOT_FOUND", "sample not found", status_code=404)
    db.delete(sample)
    return envelope(request, {"sampleId": sample_id, "deleted": True})


@router.post("/calibrations", status_code=201)
def create_calibration(
    request: Request,
    principal: Principal = Depends(require_scope("admin")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    samples = list(
        db.scalars(
            select(ScoringSample)
            .where(ScoringSample.tenant_id == principal.tenant_id)
            .order_by(ScoringSample.created_at.asc())
        )
    )
    vectors = [
        SampleVector(
            task_id=item.task_id,
            human_score=float(item.overall_score),
            human_grade=item.grade,
            dimensions={key: float(value) for key, value in (item.dimension_scores or {}).items()},
        )
        for item in samples
    ]
    try:
        config, metrics = fit_calibration(vectors, settings.calibration_min_samples)
    except CalibrationError as exc:
        raise AppError(
            "CALIBRATION_INSUFFICIENT_SAMPLES",
            str(exc),
            status_code=422,
            details=exc.details,
        ) from exc

    run = CalibrationRun(
        id=new_id("cal"),
        tenant_id=principal.tenant_id,
        status="COMPUTED",
        sample_count=metrics.get("sampleCount", 0),
        metrics_json=metrics,
        config_json=config_to_json(config),
        created_by=principal.tenant_id,
    )
    db.add(run)
    db.flush()
    return envelope(request, calibration_view(run))


@router.get("/calibrations")
def list_calibrations(
    request: Request,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=50),
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conditions = [CalibrationRun.tenant_id == principal.tenant_id]
    total = db.scalar(select(func.count()).select_from(CalibrationRun).where(*conditions)) or 0
    rows = list(
        db.scalars(
            select(CalibrationRun)
            .where(*conditions)
            .order_by(CalibrationRun.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
    )
    return envelope(
        request,
        {
            "items": [calibration_view(item) for item in rows],
            "total": total,
            "page": page,
            "size": size,
        },
    )


@router.get("/calibrations/active")
def active_calibration(
    request: Request,
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = db.scalar(
        select(CalibrationRun)
        .where(
            CalibrationRun.tenant_id == principal.tenant_id,
            CalibrationRun.status == "ACTIVE",
        )
        .order_by(CalibrationRun.activated_at.desc())
    )
    return envelope(request, calibration_view(row) if row else None)


@router.post("/calibrations/{calibration_id}/activate")
def activate_calibration(
    request: Request,
    calibration_id: str,
    principal: Principal = Depends(require_scope("admin")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = db.get(CalibrationRun, calibration_id)
    if row is None or row.tenant_id != principal.tenant_id:
        raise AppError("NOT_FOUND", "calibration not found", status_code=404)
    db.execute(
        update(CalibrationRun)
        .where(
            CalibrationRun.tenant_id == principal.tenant_id,
            CalibrationRun.status == "ACTIVE",
        )
        .values(status="ARCHIVED")
    )
    row.status = "ACTIVE"
    row.activated_at = datetime.now(UTC)
    db.flush()
    return envelope(request, calibration_view(row))


@router.post("/calibrations/deactivate")
def deactivate_calibration(
    request: Request,
    principal: Principal = Depends(require_scope("admin")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    result = db.execute(
        update(CalibrationRun)
        .where(
            CalibrationRun.tenant_id == principal.tenant_id,
            CalibrationRun.status == "ACTIVE",
        )
        .values(status="ARCHIVED")
    )
    return envelope(request, {"deactivated": result.rowcount or 0})
