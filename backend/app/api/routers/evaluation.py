from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_db, require_scope
from app.api.errors import AppError
from app.api.schemas.common import envelope, iso
from app.config.settings import Settings, get_settings
from app.evaluation.service import EvaluationError, create_eval_run
from app.integration.object_store import get_object_store
from app.orchestrator.task_service import get_task
from app.storage.ids import new_id
from app.storage.models import EvalDataset, EvalRun, EvalSample, Report

router = APIRouter(prefix="/api/v1/eval", tags=["evaluation"])

_SPLITS = {"DEV", "TEST"}


class DatasetIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str | None = None
    rulePackId: str | None = None


class LabelIn(BaseModel):
    category: str = Field(min_length=1, max_length=64)
    subCategory: str | None = None
    severity: str = "UNKNOWN"
    startMs: int = Field(ge=0)
    endMs: int = Field(ge=0)


class EvalSampleIn(BaseModel):
    taskId: str
    labeler: str = Field(min_length=1, max_length=64)
    split: str = "TEST"
    violations: list[LabelIn] = Field(default_factory=list)
    notes: str | None = None


class EvalSampleBatchIn(BaseModel):
    samples: list[EvalSampleIn]


def dataset_view(item: EvalDataset, sample_count: int | None = None) -> dict[str, Any]:
    view = {
        "datasetId": item.id,
        "name": item.name,
        "description": item.description,
        "rulePackId": item.rule_pack_id,
        "status": item.status,
        "createdBy": item.created_by,
        "createdAt": iso(item.created_at),
    }
    if sample_count is not None:
        view["sampleCount"] = sample_count
    return view


def run_view(item: EvalRun) -> dict[str, Any]:
    return {
        "runId": item.id,
        "datasetId": item.dataset_id,
        "status": item.status,
        "sampleCount": item.sample_count,
        "metrics": item.metrics_json or {},
        "config": item.config_json or {},
        "reportKey": item.report_key,
        "error": item.error_msg,
        "createdBy": item.created_by,
        "startedAt": iso(item.started_at),
        "finishedAt": iso(item.finished_at),
        "createdAt": iso(item.created_at),
    }


def _get_dataset(db: Session, tenant_id: str, dataset_id: str) -> EvalDataset:
    dataset = db.get(EvalDataset, dataset_id)
    if dataset is None or dataset.tenant_id != tenant_id:
        raise AppError("NOT_FOUND", "eval dataset not found", status_code=404)
    return dataset


def _sample_view(item: EvalSample) -> dict[str, Any]:
    payload = item.ground_truth_json or {}
    return {
        "sampleId": item.id,
        "datasetId": item.dataset_id,
        "taskId": item.task_id,
        "labeler": item.labeler,
        "split": item.split,
        "violations": payload.get("violations") or [],
        "notes": item.notes,
        "createdAt": iso(item.created_at),
    }


def _upsert_sample(
    db: Session, *, dataset: EvalDataset, payload: EvalSampleIn
) -> tuple[EvalSample, bool]:
    get_task(db, dataset.tenant_id, payload.taskId)
    report = db.scalar(select(Report).where(Report.task_id == payload.taskId))
    if report is None:
        raise AppError(
            "EVAL_TASK_NOT_READY",
            "task has no report; annotations require a completed task",
            status_code=409,
            details={"taskId": payload.taskId},
        )
    split = payload.split.upper()
    if split not in _SPLITS:
        raise AppError("VALIDATION_FAILED", "split must be DEV or TEST", status_code=422)
    for label in payload.violations:
        if label.endMs < label.startMs:
            raise AppError(
                "VALIDATION_FAILED",
                "endMs must be greater than or equal to startMs",
                status_code=422,
            )
    ground_truth = {
        "violations": [
            {
                "category": label.category.strip(),
                "subCategory": label.subCategory,
                "severity": label.severity.upper(),
                "startMs": label.startMs,
                "endMs": label.endMs,
            }
            for label in payload.violations
        ]
    }

    existing = db.scalar(
        select(EvalSample).where(
            EvalSample.dataset_id == dataset.id,
            EvalSample.task_id == payload.taskId,
            EvalSample.labeler == payload.labeler,
        )
    )
    if existing is not None:
        existing.split = split
        existing.ground_truth_json = ground_truth
        existing.notes = payload.notes
        return existing, False

    sample = EvalSample(
        id=new_id("evalsample"),
        dataset_id=dataset.id,
        task_id=payload.taskId,
        labeler=payload.labeler,
        split=split,
        ground_truth_json=ground_truth,
        notes=payload.notes,
    )
    db.add(sample)
    db.flush()
    return sample, True


@router.post("/datasets", status_code=201)
def create_dataset(
    request: Request,
    payload: DatasetIn,
    principal: Principal = Depends(require_scope("tasks:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    exists = db.scalar(
        select(EvalDataset).where(
            EvalDataset.tenant_id == principal.tenant_id,
            EvalDataset.name == payload.name,
        )
    )
    if exists is not None:
        raise AppError("EVAL_DATASET_EXISTS", "dataset name already exists", status_code=409)
    dataset = EvalDataset(
        id=new_id("evalds"),
        tenant_id=principal.tenant_id,
        name=payload.name,
        description=payload.description,
        rule_pack_id=payload.rulePackId,
        created_by=principal.tenant_id,
    )
    db.add(dataset)
    db.flush()
    return envelope(request, dataset_view(dataset, 0))


@router.get("/datasets")
def list_datasets(
    request: Request,
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    datasets = list(
        db.scalars(
            select(EvalDataset)
            .where(EvalDataset.tenant_id == principal.tenant_id)
            .order_by(EvalDataset.created_at.desc())
        )
    )
    counts = dict(
        db.execute(
            select(EvalSample.dataset_id, func.count())
            .where(EvalSample.dataset_id.in_([item.id for item in datasets]))
            .group_by(EvalSample.dataset_id)
        ).all()
    ) if datasets else {}
    return envelope(
        request,
        {"items": [dataset_view(item, int(counts.get(item.id, 0))) for item in datasets]},
    )


@router.get("/datasets/{dataset_id}")
def get_dataset(
    request: Request,
    dataset_id: str,
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    dataset = _get_dataset(db, principal.tenant_id, dataset_id)
    count = db.scalar(
        select(func.count()).select_from(EvalSample).where(EvalSample.dataset_id == dataset.id)
    ) or 0
    return envelope(request, dataset_view(dataset, int(count)))


@router.get("/datasets/{dataset_id}/samples")
def list_samples(
    request: Request,
    dataset_id: str,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    split: str | None = Query(default=None),
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    dataset = _get_dataset(db, principal.tenant_id, dataset_id)
    conditions = [EvalSample.dataset_id == dataset.id]
    if split:
        conditions.append(EvalSample.split == split.upper())
    total = db.scalar(select(func.count()).select_from(EvalSample).where(*conditions)) or 0
    rows = list(
        db.scalars(
            select(EvalSample)
            .where(*conditions)
            .order_by(EvalSample.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
    )
    return envelope(
        request,
        {"items": [_sample_view(item) for item in rows], "total": total, "page": page, "size": size},
    )


@router.post("/datasets/{dataset_id}/samples/batch")
def import_samples(
    request: Request,
    dataset_id: str,
    payload: EvalSampleBatchIn,
    principal: Principal = Depends(require_scope("tasks:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    dataset = _get_dataset(db, principal.tenant_id, dataset_id)
    if not payload.samples:
        raise AppError("VALIDATION_FAILED", "samples must not be empty", status_code=422)
    if len(payload.samples) > 500:
        raise AppError("VALIDATION_FAILED", "at most 500 samples per import", status_code=422)

    created = 0
    updated = 0
    errors: list[dict[str, Any]] = []
    for index, item in enumerate(payload.samples):
        try:
            _sample, is_created = _upsert_sample(db, dataset=dataset, payload=item)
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


@router.delete("/datasets/{dataset_id}/samples/{sample_id}")
def delete_sample(
    request: Request,
    dataset_id: str,
    sample_id: str,
    principal: Principal = Depends(require_scope("tasks:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    dataset = _get_dataset(db, principal.tenant_id, dataset_id)
    sample = db.get(EvalSample, sample_id)
    if sample is None or sample.dataset_id != dataset.id:
        raise AppError("NOT_FOUND", "eval sample not found", status_code=404)
    db.delete(sample)
    return envelope(request, {"sampleId": sample_id, "deleted": True})


@router.post("/datasets/{dataset_id}/runs", status_code=201)
def run_evaluation(
    request: Request,
    dataset_id: str,
    principal: Principal = Depends(require_scope("admin")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    dataset = _get_dataset(db, principal.tenant_id, dataset_id)
    samples = list(
        db.scalars(
            select(EvalSample)
            .where(EvalSample.dataset_id == dataset.id)
            .order_by(EvalSample.created_at.asc())
        )
    )
    if not samples:
        raise AppError("EVAL_DATASET_EMPTY", "dataset has no samples", status_code=422)
    try:
        run = create_eval_run(
            db,
            dataset=dataset,
            samples=samples,
            store=get_object_store(),
            created_by=principal.tenant_id,
        )
    except EvaluationError as exc:
        raise AppError("EVAL_RUN_FAILED", str(exc), status_code=422) from exc
    return envelope(request, run_view(run))


@router.get("/runs")
def list_runs(
    request: Request,
    dataset_id: str | None = Query(default=None, alias="datasetId"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conditions = [EvalRun.tenant_id == principal.tenant_id]
    if dataset_id:
        conditions.append(EvalRun.dataset_id == dataset_id)
    total = db.scalar(select(func.count()).select_from(EvalRun).where(*conditions)) or 0
    rows = list(
        db.scalars(
            select(EvalRun)
            .where(*conditions)
            .order_by(EvalRun.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
    )
    return envelope(
        request,
        {"items": [run_view(item) for item in rows], "total": total, "page": page, "size": size},
    )


@router.get("/runs/{run_id}")
def get_run(
    request: Request,
    run_id: str,
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = db.get(EvalRun, run_id)
    if run is None or run.tenant_id != principal.tenant_id:
        raise AppError("NOT_FOUND", "eval run not found", status_code=404)
    return envelope(request, run_view(run))


@router.get("/runs/{run_id}/report")
def download_run_report(
    run_id: str,
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> Response:
    run = db.get(EvalRun, run_id)
    if run is None or run.tenant_id != principal.tenant_id:
        raise AppError("NOT_FOUND", "eval run not found", status_code=404)
    if not run.report_key:
        raise AppError("EVAL_REPORT_NOT_FOUND", "run has no report", status_code=404)
    body = get_object_store().get_bytes(run.report_key)
    return Response(
        content=body,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{run.id}.md"'},
    )
