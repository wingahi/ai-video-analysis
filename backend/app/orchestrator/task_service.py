from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.config.settings import Settings
from app.integration.download import download_to_file
from app.integration.object_store import ObjectStore, get_object_store
from app.judge.rule_catalog import catalog_pack, pack_config
from app.media.probe import probe_video
from app.storage.ids import new_id
from app.storage.models import AnalysisTask, AuditLog, TaskStage, VideoAsset


@dataclass(frozen=True)
class CreateOptions:
    profile: str = "standard"
    priority: str = "normal"
    language: str = "zh-CN"
    rule_pack_id: str | None = None
    callback_url: str | None = None


@dataclass(frozen=True)
class CreateResult:
    task: AnalysisTask
    created: bool


def resolve_rule_catalog(rule_pack_id: str | None, settings: Settings) -> dict:
    """从静态门禁目录解析规则包；知识正文由外部 wgh-rag 知识库提供。"""
    try:
        return catalog_pack(rule_pack_id)
    except KeyError as exc:
        raise AppError("RULE_PACK_INVALID", "unknown rule pack id", status_code=422) from exc


def snapshot_rule_pack(pack: dict, settings: Settings) -> dict:
    return {
        "rulePackId": pack["id"],
        "rulePackName": pack["name"],
        "version": pack["version"],
        "windowModel": settings.wgh_rag_judge_model,
        "windowId": None,
        "kbIds": [],
        "promptVersion": pack["promptVersion"],
        "citationMode": settings.wgh_rag_citation_mode,
        "judgeRuns": settings.wgh_rag_judge_runs,
        "config": pack_config(pack),
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _find_idempotent(
    session: Session, tenant_id: str, key: str, request_hash: str
) -> AnalysisTask | None:
    task = session.scalar(
        select(AnalysisTask).where(
            AnalysisTask.tenant_id == tenant_id, AnalysisTask.idempotency_key == key
        )
    )
    if task is None:
        return None
    if task.idempotency_request_hash != request_hash:
        raise AppError(
            "IDEMPOTENCY_CONFLICT",
            "Idempotency-Key was used with a different request body",
            status_code=409,
        )
    return task


def create_task(
    session: Session,
    *,
    tenant_id: str,
    actor: str,
    options: CreateOptions,
    idempotency_key: str | None,
    request_hash: str,
    source_type: str,
    source_uri: str | None,
    upload_path: Path | None,
    filename: str | None,
    settings: Settings,
    store: ObjectStore | None = None,
) -> CreateResult:
    if idempotency_key:
        existing = _find_idempotent(session, tenant_id, idempotency_key, request_hash)
        if existing is not None:
            return CreateResult(task=existing, created=False)

    object_store = store or get_object_store()
    rule_pack = resolve_rule_catalog(options.rule_pack_id, settings)
    work_dir = Path(upload_path).parent if upload_path else Path("var/tmp")
    work_dir.mkdir(parents=True, exist_ok=True)
    local_path = Path(upload_path) if upload_path else work_dir / f"{new_id('src')}.bin"

    try:
        if source_type == "url":
            if not source_uri:
                raise AppError("INVALID_REQUEST", "url is required")
            download_to_file(
                source_uri,
                local_path,
                max_bytes=settings.max_upload_bytes,
                timeout_seconds=settings.ffmpeg_timeout_seconds,
            )
        elif source_type == "object_key":
            if not source_uri or not object_store.exists(source_uri):
                raise AppError("SOURCE_NOT_FOUND", "object key does not exist", status_code=404)
            object_store.download(source_uri, local_path)
        elif source_type not in {"upload", "stream"}:
            raise AppError("INVALID_REQUEST", "unsupported source type")

        if local_path.stat().st_size > settings.max_upload_bytes:
            raise AppError("PAYLOAD_TOO_LARGE", "file exceeds size limit", status_code=413)
        metadata = probe_video(local_path, settings)
        sha256 = _sha256_file(local_path)

        video = session.scalar(
            select(VideoAsset).where(
                VideoAsset.tenant_id == tenant_id,
                VideoAsset.sha256 == sha256,
                VideoAsset.status == "READY",
            )
        )
        if video is None:
            video_id = new_id("vid")
            suffix = Path(filename or local_path.name).suffix.lower() or ".mp4"
            storage_key = f"videos/{video_id}/source{suffix}"
            content_type = "video/mp4" if suffix == ".mp4" else "application/octet-stream"
            object_store.put_file(storage_key, local_path, content_type)
            video = VideoAsset(
                id=video_id,
                tenant_id=tenant_id,
                sha256=sha256,
                source_type=source_type,
                source_uri=source_uri,
                storage_key=storage_key,
                duration_ms=metadata.duration_ms,
                width=metadata.width,
                height=metadata.height,
                fps=metadata.fps,
                codec=metadata.codec,
                has_audio=metadata.has_audio,
                language=options.language,
                status="READY",
                expires_at=datetime.now(UTC) + timedelta(days=settings.retention_video_days),
            )
            session.add(video)
            session.flush()

        task = AnalysisTask(
            id=new_id("task"),
            tenant_id=tenant_id,
            video_id=video.id,
            rule_pack_id=rule_pack["id"],
            rule_pack_snapshot=snapshot_rule_pack(rule_pack, settings),
            profile=options.profile,
            status="QUEUED",
            progress=0,
            priority=options.priority,
            idempotency_key=idempotency_key,
            idempotency_request_hash=request_hash if idempotency_key else None,
            callback_url=options.callback_url,
        )
        session.add(task)
        session.add(
            AuditLog(
                tenant_id=tenant_id,
                actor=actor,
                action="task.create",
                resource=task.id,
                detail_json={
                    "videoId": video.id,
                    "rulePackId": rule_pack["id"],
                    "profile": options.profile,
                },
            )
        )
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            if idempotency_key:
                existing = _find_idempotent(session, tenant_id, idempotency_key, request_hash)
                if existing is not None:
                    return CreateResult(task=existing, created=False)
            raise
        return CreateResult(task=task, created=True)
    finally:
        if upload_path is None and local_path.exists():
            local_path.unlink(missing_ok=True)


def get_task(session: Session, tenant_id: str, task_id: str) -> AnalysisTask:
    task = session.scalar(
        select(AnalysisTask).where(
            AnalysisTask.id == task_id, AnalysisTask.tenant_id == tenant_id
        )
    )
    if task is None:
        raise AppError("NOT_FOUND", "task not found", status_code=404)
    return task


def get_stages(session: Session, task_id: str) -> list[TaskStage]:
    return list(
        session.scalars(
            select(TaskStage)
            .where(TaskStage.task_id == task_id)
            .order_by(TaskStage.started_at.asc(), TaskStage.id.asc())
        )
    )


def cancel_task(session: Session, tenant_id: str, task_id: str, actor: str) -> AnalysisTask:
    task = get_task(session, tenant_id, task_id)
    if task.status in {"COMPLETED", "FAILED", "CANCELLED"}:
        raise AppError("INVALID_REQUEST", "task is already finished", status_code=409)
    if task.status in {"CREATED", "QUEUED"}:
        task.status = "CANCELLED"
        task.finished_at = datetime.now(UTC)
    else:
        task.cancel_requested = True
    session.add(
        AuditLog(tenant_id=tenant_id, actor=actor, action="task.cancel", resource=task.id)
    )
    session.commit()
    return task


def retry_task(
    session: Session, tenant_id: str, task_id: str, actor: str
) -> tuple[AnalysisTask, int]:
    task = get_task(session, tenant_id, task_id)
    if task.status != "FAILED":
        raise AppError("TASK_NOT_RETRYABLE", "only FAILED tasks can be retried", status_code=409)
    resume = task.resume_stage or task.current_stage or "INGESTING"
    max_attempt = session.scalar(
        select(func.max(TaskStage.attempt)).where(
            TaskStage.task_id == task.id, TaskStage.stage == resume
        )
    )
    task.status = "QUEUED"
    task.resume_stage = resume
    task.cancel_requested = False
    task.error_code = None
    task.error_msg = None
    task.finished_at = None
    session.add(
        AuditLog(
            tenant_id=tenant_id,
            actor=actor,
            action="task.retry",
            resource=task.id,
            detail_json={"resumeStage": resume},
        )
    )
    session.commit()
    return task, int(max_attempt or 0) + 1


def cleanup_dir(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
