from __future__ import annotations

import mimetypes
import time

from fastapi import APIRouter
from fastapi.responses import FileResponse

from app.api.errors import AppError, NotFound
from app.integration.object_store import LocalObjectStore, get_object_store

router = APIRouter(prefix="/api/v1/objects", tags=["objects"])


@router.get("/{key:path}")
def download_object(key: str, expires: int, signature: str) -> FileResponse:
    """文件系统对象存储的短期签名下载；签名与过期时间共同构成访问凭据。"""
    store = get_object_store()
    if not isinstance(store, LocalObjectStore):
        raise NotFound("object download endpoint is only available with the local store")
    if not store.verify(key, expires, signature):
        raise AppError("FORBIDDEN", "invalid or expired object signature")
    path = store.resolve_file(key)
    if path is None:
        raise NotFound("object not found")
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    remaining = max(1, expires - int(time.time()))
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Cache-Control": f"private, max-age={remaining}"},
    )
