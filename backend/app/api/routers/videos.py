from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_db, require_scope
from app.api.errors import AppError
from app.api.schemas.common import envelope
from app.integration.object_store import get_object_store
from app.storage.models import AnalysisTask, AuditLog, VideoAsset

router = APIRouter(prefix="/api/v1/videos", tags=["videos"])


@router.delete("/{video_id}", status_code=202)
def delete_video(
    request: Request,
    video_id: str,
    principal: Principal = Depends(require_scope("videos:delete")),
    db: Session = Depends(get_db),
):
    video = db.scalar(
        select(VideoAsset).where(
            VideoAsset.id == video_id, VideoAsset.tenant_id == principal.tenant_id
        )
    )
    if video is None:
        raise AppError("NOT_FOUND", "video not found", status_code=404)

    store = get_object_store()
    tasks = list(db.scalars(select(AnalysisTask).where(AnalysisTask.video_id == video.id)))
    for task in tasks:
        store.delete_prefix(f"tasks/{task.id}/")
        store.delete_prefix(f"reports/{task.id}")
    store.delete_prefix(f"videos/{video.id}/")

    video.status = "DELETED"
    db.add(
        AuditLog(
            tenant_id=principal.tenant_id,
            actor=principal.tenant_id,
            action="video.delete",
            resource=video.id,
            detail_json={"tasks": [task.id for task in tasks], "at": datetime.now(UTC).isoformat()},
        )
    )
    db.delete(video)
    db.commit()
    return envelope(request, {"videoId": video_id, "status": "DELETED"})
