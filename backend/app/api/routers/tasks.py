from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, UploadFile
from starlette.datastructures import UploadFile as StarletteUploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import Principal, get_db, require_scope
from app.api.errors import AppError
from app.api.schemas.common import envelope, iso
from app.api.schemas.task import TaskCreateIn
from app.config.constants import PRIORITIES, PROFILES
from app.config.settings import Settings, get_settings
from app.observability.logging import get_logger
from app.orchestrator.queue import get_task_queue
from app.orchestrator.task_service import (
    CreateOptions,
    cancel_task,
    cleanup_dir,
    create_task,
    get_stages,
    get_task,
    retry_task,
)
from app.storage.models import AnalysisTask, Report, TaskStage

router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])
logger = get_logger(__name__)


def _validate_options(profile: str, priority: str, language: str) -> None:
    if profile not in PROFILES:
        raise AppError("INVALID_REQUEST", "profile must be fast/standard/deep")
    if priority not in PRIORITIES:
        raise AppError("INVALID_REQUEST", "priority must be low/normal/high")
    if language != "zh-CN":
        raise AppError("INVALID_REQUEST", "only zh-CN is supported in P0")


def task_view(task: AnalysisTask, stages: list[TaskStage]) -> dict[str, Any]:
    snapshot = task.rule_pack_snapshot or {}
    return {
        "taskId": task.id,
        "videoId": task.video_id,
        "status": task.status,
        "progress": task.progress,
        "profile": task.profile,
        "priority": task.priority,
        "rulePackId": task.rule_pack_id,
        "rulePackVersion": snapshot.get("version"),
        "currentStage": task.current_stage,
        "cancelRequested": task.cancel_requested,
        "error": (
            {"code": task.error_code, "message": task.error_msg}
            if task.error_code
            else None
        ),
        "createdAt": iso(task.created_at),
        "startedAt": iso(task.started_at),
        "finishedAt": iso(task.finished_at),
        "stages": [
            {
                "name": stage.stage,
                "status": stage.status,
                "attempt": stage.attempt,
                "startedAt": iso(stage.started_at),
                "finishedAt": iso(stage.finished_at),
                "errorCode": stage.error_code,
                "errorMessage": stage.error_msg,
            }
            for stage in stages
        ],
    }


def _enqueue_initial(task_id: str) -> None:
    try:
        get_task_queue().enqueue_stage(task_id, "INGESTING", 1)
    except Exception:
        logger.exception("enqueue_failed", task_id=task_id, stage="INGESTING")


@router.post("", status_code=202)
async def create_task_endpoint(
    request: Request,
    principal: Principal = Depends(require_scope("tasks:write")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    idempotency_key = request.headers.get("Idempotency-Key")
    tmpdir = Path(tempfile.mkdtemp(prefix="aiva_task_"))
    try:
        content_type = request.headers.get("content-type", "").lower()
        if content_type.startswith("multipart/form-data"):
            form = await request.form()
            upload = form.get("file")
            logger.info(
                "task_create_form",
                content_type=content_type[:100],
                form_keys=sorted(form.keys()),
                file_type=type(upload).__name__ if upload is not None else None,
            )
            if not isinstance(upload, (UploadFile, StarletteUploadFile)):
                raise AppError("INVALID_REQUEST", "file is required when source.type=upload")
            profile = str(form.get("profile") or "standard")
            priority = str(form.get("priority") or "normal")
            language = str(form.get("language") or "zh-CN")
            _validate_options(profile, priority, language)
            options = CreateOptions(
                profile=profile,
                priority=priority,
                language=language,
                rule_pack_id=str(form.get("rulePackId") or "") or None,
                callback_url=str(form.get("callbackUrl") or "") or None,
            )
            suffix = Path(upload.filename or "source.mp4").suffix.lower() or ".mp4"
            dest = tmpdir / f"source{suffix}"
            digest = hashlib.sha256()
            size = 0
            with dest.open("wb") as handle:
                while chunk := await upload.read(1024 * 1024):
                    size += len(chunk)
                    if size > settings.max_upload_bytes:
                        raise AppError("PAYLOAD_TOO_LARGE", "file exceeds size limit", status_code=413)
                    digest.update(chunk)
                    handle.write(chunk)
            logger.info(
                "task_upload_received",
                filename=upload.filename,
                size=size,
                content_type=upload.content_type,
            )
            request_hash = hashlib.sha256(
                json.dumps(
                    {
                        "fileSha256": digest.hexdigest(),
                        "profile": options.profile,
                        "priority": options.priority,
                        "language": options.language,
                        "rulePackId": options.rule_pack_id,
                        "callbackUrl": options.callback_url,
                    },
                    sort_keys=True,
                ).encode()
            ).hexdigest()
            result = await run_in_threadpool(
                create_task,
                db,
                tenant_id=principal.tenant_id,
                actor=principal.tenant_id,
                options=options,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                source_type="upload",
                source_uri=None,
                upload_path=dest,
                filename=upload.filename,
                settings=settings,
            )
        else:
            raw = await request.body()
            try:
                payload = TaskCreateIn.model_validate_json(raw or b"{}")
            except ValidationError as exc:
                raise AppError(
                    "VALIDATION_FAILED",
                    "request validation failed",
                    status_code=422,
                    details={"errors": exc.errors()},
                ) from exc
            source_uri = payload.source.url if payload.source.type == "url" else payload.source.objectKey
            if not source_uri:
                raise AppError("INVALID_REQUEST", "source.url or source.objectKey is required")
            options = CreateOptions(
                profile=payload.profile,
                priority=payload.priority,
                language=payload.language,
                rule_pack_id=payload.rulePackId,
                callback_url=payload.callbackUrl,
            )
            request_hash = hashlib.sha256(raw).hexdigest()
            result = await run_in_threadpool(
                create_task,
                db,
                tenant_id=principal.tenant_id,
                actor=principal.tenant_id,
                options=options,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                source_type=payload.source.type,
                source_uri=source_uri,
                upload_path=None,
                filename=None,
                settings=settings,
            )

        if result.created:
            _enqueue_initial(result.task.id)
        stages = get_stages(db, result.task.id)
        return JSONResponse(
            status_code=202,
            content=envelope(request, task_view(result.task, stages)),
        )
    finally:
        cleanup_dir(tmpdir)


@router.get("")
def list_tasks(
    request: Request,
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conditions = [AnalysisTask.tenant_id == principal.tenant_id]
    if status:
        conditions.append(AnalysisTask.status == status)
    total = db.scalar(select(func.count()).select_from(AnalysisTask).where(*conditions)) or 0
    rows = list(
        db.scalars(
            select(AnalysisTask)
            .where(*conditions)
            .order_by(AnalysisTask.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
    )
    items = [
        {
            "taskId": task.id,
            "videoId": task.video_id,
            "status": task.status,
            "progress": task.progress,
            "profile": task.profile,
            "priority": task.priority,
            "currentStage": task.current_stage,
            "errorCode": task.error_code,
            "createdAt": iso(task.created_at),
            "finishedAt": iso(task.finished_at),
        }
        for task in rows
    ]
    return envelope(request, {"items": items, "total": total, "page": page, "size": size})


@router.get("/export")
def export_tasks(
    request: Request,
    status: str | None = Query(default=None),
    limit: int = Query(default=1000, ge=1, le=5000),
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    conditions = [AnalysisTask.tenant_id == principal.tenant_id]
    if status:
        conditions.append(AnalysisTask.status == status)
    tasks = list(
        db.scalars(
            select(AnalysisTask)
            .where(*conditions)
            .order_by(AnalysisTask.created_at.desc())
            .limit(limit)
        )
    )
    reports = {
        report.task_id: report
        for report in db.scalars(
            select(Report).where(Report.task_id.in_([task.id for task in tasks]))
        )
    } if tasks else {}

    def lines():
        for task in tasks:
            report = reports.get(task.id)
            payload = report.payload_json if report else {}
            yield (
                json.dumps(
                    {
                        "taskId": task.id,
                        "videoId": task.video_id,
                        "status": task.status,
                        "profile": task.profile,
                        "rulePackId": task.rule_pack_id,
                        "decision": (payload.get("decision") or {}).get("result"),
                        "qualityGrade": (payload.get("quality") or {}).get("grade"),
                        "summary": report.summary if report else task.error_msg,
                        "createdAt": iso(task.created_at),
                        "finishedAt": iso(task.finished_at),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

    return StreamingResponse(
        lines(),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": 'attachment; filename="tasks.jsonl"'},
    )


@router.get("/{task_id}")
def get_task_endpoint(
    request: Request,
    task_id: str,
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    task = get_task(db, principal.tenant_id, task_id)
    return envelope(request, task_view(task, get_stages(db, task.id)))


@router.post("/{task_id}/cancel")
def cancel_task_endpoint(
    request: Request,
    task_id: str,
    principal: Principal = Depends(require_scope("tasks:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    task = cancel_task(db, principal.tenant_id, task_id, principal.tenant_id)
    return envelope(request, task_view(task, get_stages(db, task.id)))


@router.post("/{task_id}/retry", status_code=202)
def retry_task_endpoint(
    request: Request,
    task_id: str,
    principal: Principal = Depends(require_scope("tasks:write")),
    db: Session = Depends(get_db),
) -> JSONResponse:
    task, attempt = retry_task(db, principal.tenant_id, task_id, principal.tenant_id)
    try:
        get_task_queue().enqueue_stage(task.id, task.resume_stage or "INGESTING", attempt)
    except Exception:
        logger.exception("enqueue_failed", task_id=task.id, stage=task.resume_stage)
    return JSONResponse(
        status_code=202,
        content=envelope(request, task_view(task, get_stages(db, task.id))),
    )
