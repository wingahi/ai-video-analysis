from __future__ import annotations

import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select

from app.config.settings import Settings, get_settings
from app.integration.object_store import get_object_store
from app.observability.logging import get_logger
from app.orchestrator.queue import get_task_queue
from app.orchestrator.task_service import CreateOptions, create_task
from app.storage.db import SessionLocal
from app.storage.ids import new_id
from app.storage.models import StreamSegment, StreamSource

logger = get_logger(__name__)


class StreamCaptureError(RuntimeError):
    pass


def _capture_segment(stream: StreamSource, settings: Settings, work_dir: Path) -> Path:
    """用 ffmpeg 从直播源截取定长切片；失败即抛出，不产生空文件。"""
    work_dir.mkdir(parents=True, exist_ok=True)
    target = work_dir / f"segment_{int(time.time())}.mp4"
    command = [
        "ffmpeg", "-nostdin", "-y", "-hide_banner", "-loglevel", "error",
    ]
    if stream.url.startswith("rtsp://"):
        command += ["-rtsp_transport", "tcp"]
    command += [
        "-i", stream.url,
        "-t", str(stream.segment_seconds),
        "-c", "copy",
        "-movflags", "+faststart",
        str(target),
    ]
    try:
        subprocess.run(
            command, capture_output=True, timeout=settings.stream_segment_timeout_seconds, check=True
        )
    except FileNotFoundError as exc:
        raise StreamCaptureError("ffmpeg binary is missing") from exc
    except subprocess.SubprocessError as exc:
        stderr = getattr(exc, "stderr", None)
        detail = stderr.decode("utf-8", errors="replace")[:300] if stderr else str(exc)
        raise StreamCaptureError(f"ffmpeg capture failed: {detail}") from exc
    if not target.exists() or target.stat().st_size == 0:
        raise StreamCaptureError("capture produced an empty segment")
    return target


def _ingest_once(stream_id: str, settings: Settings) -> None:
    store = get_object_store()
    work_dir = Path("var/tmp") / "streams" / stream_id
    with SessionLocal() as session:
        stream = session.get(StreamSource, stream_id)
        if stream is None or stream.status != "ACTIVE":
            return
        next_seq = (
            session.scalar(
                select(func.max(StreamSegment.seq)).where(StreamSegment.stream_id == stream.id)
            )
            or 0
        ) + 1
        try:
            local_path = _capture_segment(stream, settings, work_dir)
        except StreamCaptureError as exc:
            stream.consecutive_failures += 1
            stream.last_error = str(exc)[:500]
            if stream.consecutive_failures >= settings.stream_max_consecutive_failures:
                stream.status = "ERROR"
                stream.stopped_at = datetime.now(UTC)
                logger.error("stream_capture_disabled", stream_id=stream.id, error=stream.last_error)
            session.commit()
            logger.warning("stream_capture_failed", stream_id=stream.id, error=str(exc))
            return

        object_key = f"streams/{stream.id}/segments/{next_seq}.mp4"
        store.put_file(object_key, local_path, "video/mp4")
        segment = StreamSegment(
            id=new_id("sseg"),
            stream_id=stream.id,
            seq=next_seq,
            object_key=object_key,
            status="INGESTED",
            started_at=datetime.now(UTC),
            finished_at=datetime.now(UTC),
        )
        session.add(segment)

        result = create_task(
            session,
            tenant_id=stream.tenant_id,
            actor=f"stream:{stream.id}",
            options=CreateOptions(profile=stream.profile, rule_pack_id=stream.rule_pack_id),
            idempotency_key=f"stream:{stream.id}:{next_seq}",
            request_hash=f"stream:{stream.id}:{next_seq}",
            source_type="stream",
            source_uri=stream.url,
            upload_path=local_path,
            filename=f"stream_{stream.id}_{next_seq}.mp4",
            settings=settings,
            store=store,
        )
        segment.task_id = result.task.id
        stream.consecutive_failures = 0
        stream.last_error = None
        session.commit()

        local_path.unlink(missing_ok=True)
        if result.created:
            try:
                get_task_queue().enqueue_stage(result.task.id, "INGESTING", 1)
            except Exception:
                logger.exception("stream_task_enqueue_failed", task_id=result.task.id)
        logger.info("stream_segment_ingested", stream_id=stream.id, seq=next_seq, task_id=result.task.id)


class StreamSupervisor(threading.Thread):
    """直播切片监督线程：为每个 ACTIVE 流顺序截取定长切片并复用分析管线。"""

    def __init__(self) -> None:
        super().__init__(name="stream-supervisor", daemon=True)
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        settings = get_settings()
        logger.info("stream_supervisor_started")
        while not self._stop_event.is_set():
            try:
                with SessionLocal() as session:
                    stream_ids = list(
                        session.scalars(
                            select(StreamSource.id).where(StreamSource.status == "ACTIVE")
                        )
                    )
                for stream_id in stream_ids:
                    if self._stop_event.is_set():
                        break
                    _ingest_once(stream_id, settings)
            except Exception:
                logger.exception("stream_supervisor_tick_failed")
            self._stop_event.wait(settings.stream_poll_interval_seconds)
        logger.info("stream_supervisor_stopped")
