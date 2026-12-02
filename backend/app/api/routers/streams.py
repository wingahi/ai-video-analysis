from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_db, require_scope
from app.api.errors import AppError
from app.api.schemas.common import envelope, iso
from app.api.schemas.stream import StreamCreateIn
from app.config.settings import Settings, get_settings
from app.storage.ids import new_id
from app.storage.models import AuditLog, StreamSegment, StreamSource

router = APIRouter(prefix="/api/v1/streams", tags=["streams"])


def stream_view(stream: StreamSource, segments: list[StreamSegment] | None = None) -> dict[str, Any]:
    return {
        "streamId": stream.id,
        "url": stream.url,
        "profile": stream.profile,
        "rulePackId": stream.rule_pack_id,
        "segmentSeconds": stream.segment_seconds,
        "status": stream.status,
        "consecutiveFailures": stream.consecutive_failures,
        "lastError": stream.last_error,
        "createdAt": iso(stream.created_at),
        "stoppedAt": iso(stream.stopped_at),
        "segments": [
            {
                "segmentId": item.id,
                "seq": item.seq,
                "objectKey": item.object_key,
                "taskId": item.task_id,
                "status": item.status,
                "startedAt": iso(item.started_at),
                "finishedAt": iso(item.finished_at),
                "error": item.error_msg,
            }
            for item in (segments or [])
        ],
    }


def _get_stream(session: Session, tenant_id: str, stream_id: str) -> StreamSource:
    stream = session.scalar(
        select(StreamSource).where(
            StreamSource.id == stream_id, StreamSource.tenant_id == tenant_id
        )
    )
    if stream is None:
        raise AppError("NOT_FOUND", "stream not found", status_code=404)
    return stream


def _segments(session: Session, stream_id: str, limit: int = 50) -> list[StreamSegment]:
    return list(
        session.scalars(
            select(StreamSegment)
            .where(StreamSegment.stream_id == stream_id)
            .order_by(StreamSegment.seq.desc())
            .limit(limit)
        )
    )


@router.post("", status_code=202)
def create_stream(
    request: Request,
    payload: StreamCreateIn,
    principal: Principal = Depends(require_scope("tasks:write")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    stream = StreamSource(
        id=new_id("str"),
        tenant_id=principal.tenant_id,
        url=payload.url,
        profile=payload.profile,
        rule_pack_id=payload.rulePackId,
        segment_seconds=payload.segmentSeconds or settings.stream_segment_seconds,
        status="ACTIVE",
        consecutive_failures=0,
    )
    db.add(stream)
    db.add(
        AuditLog(
            tenant_id=principal.tenant_id,
            actor=principal.tenant_id,
            action="stream.create",
            resource=stream.id,
            detail_json={"profile": stream.profile, "rulePackId": stream.rule_pack_id},
        )
    )
    db.commit()
    return JSONResponse(status_code=202, content=envelope(request, stream_view(stream)))


@router.get("")
def list_streams(
    request: Request,
    status: str | None = Query(default=None),
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    statement = select(StreamSource).where(StreamSource.tenant_id == principal.tenant_id)
    if status:
        statement = statement.where(StreamSource.status == status)
    rows = list(db.scalars(statement.order_by(StreamSource.created_at.desc())))
    return envelope(request, {"items": [stream_view(item) for item in rows]})


@router.get("/{stream_id}")
def get_stream(
    request: Request,
    stream_id: str,
    principal: Principal = Depends(require_scope("tasks:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stream = _get_stream(db, principal.tenant_id, stream_id)
    return envelope(request, stream_view(stream, _segments(db, stream.id)))


@router.post("/{stream_id}/stop")
def stop_stream(
    request: Request,
    stream_id: str,
    principal: Principal = Depends(require_scope("tasks:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stream = _get_stream(db, principal.tenant_id, stream_id)
    if stream.status == "STOPPED":
        raise AppError("INVALID_REQUEST", "stream is already stopped", status_code=409)
    stream.status = "STOPPED"
    stream.stopped_at = datetime.now(UTC)
    db.add(
        AuditLog(
            tenant_id=principal.tenant_id,
            actor=principal.tenant_id,
            action="stream.stop",
            resource=stream.id,
        )
    )
    db.commit()
    return envelope(request, stream_view(stream, _segments(db, stream.id)))
