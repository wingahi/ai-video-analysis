from __future__ import annotations

import signal
import time
from datetime import UTC, datetime, timedelta

import redis
from sqlalchemy import delete, select, update

from app.config.settings import get_settings
from app.integration.object_store import get_object_store
from app.observability.logging import configure_logging, get_logger
from app.orchestrator.queue import get_task_queue
from app.storage.db import SessionLocal
from app.storage.models import AnalysisTask, AuditLog, ModelRun, VideoAsset

logger = get_logger(__name__)
_running = True


def _stop(_signum: int, _frame: object) -> None:
    global _running
    _running = False


def recover_stale_tasks() -> int:
    threshold = datetime.now(UTC) - timedelta(minutes=5)
    recovered = 0
    with SessionLocal() as session:
        tasks = list(
            session.scalars(
                select(AnalysisTask).where(
                    AnalysisTask.status.in_(
                        [
                            "INGESTING",
                            "PREPROCESSING",
                            "TRANSCRIBING",
                            "PERCEIVING",
                            "RETRIEVING_RULES",
                            "JUDGING",
                            "AGGREGATING",
                        ]
                    ),
                    AnalysisTask.heartbeat_at.is_not(None),
                    AnalysisTask.heartbeat_at < threshold,
                )
            )
        )
        for task in tasks:
            task.status = "FAILED"
            task.resume_stage = task.current_stage
            task.error_code = "WORKER_LOST"
            task.error_msg = "worker heartbeat expired"
            recovered += 1
        session.commit()
    if recovered:
        logger.warning("stale_tasks_recovered", count=recovered)
    return recovered


def requeue_stuck_queued() -> int:
    threshold = datetime.now(UTC) - timedelta(minutes=10)
    client = redis.Redis.from_url(get_settings().redis_url)
    requeued = 0
    with SessionLocal() as session:
        tasks = list(
            session.scalars(
                select(AnalysisTask).where(
                    AnalysisTask.status == "QUEUED",
                    AnalysisTask.created_at < threshold,
                )
            )
        )
        for task in tasks:
            marker = f"requeue:{task.id}"
            try:
                if not client.set(marker, "1", nx=True, ex=900):
                    continue
            except redis.RedisError:
                logger.exception("requeue_marker_failed", task_id=task.id)
                continue
            try:
                get_task_queue().enqueue_stage(task.id, task.resume_stage or "INGESTING", 1)
                requeued += 1
            except Exception:
                logger.exception("requeue_failed", task_id=task.id)
    if requeued:
        logger.warning("stuck_tasks_requeued", count=requeued)
    return requeued


def purge_expired_videos() -> int:
    now = datetime.now(UTC)
    deleted = 0
    store = get_object_store()
    with SessionLocal() as session:
        videos = list(
            session.scalars(
                select(VideoAsset).where(
                    VideoAsset.expires_at.is_not(None),
                    VideoAsset.expires_at < now,
                    VideoAsset.status == "READY",
                )
            )
        )
        for video in videos:
            tasks = list(
                session.scalars(select(AnalysisTask).where(AnalysisTask.video_id == video.id))
            )
            for task in tasks:
                store.delete_prefix(f"tasks/{task.id}/")
                store.delete_prefix(f"reports/{task.id}")
            store.delete_prefix(f"videos/{video.id}/")
            video.status = "DELETED"
            deleted += 1
        session.commit()
    if deleted:
        logger.info("expired_videos_purged", count=deleted)
    return deleted


def purge_model_outputs() -> int:
    settings = get_settings()
    cutoff = datetime.now(UTC) - timedelta(days=settings.retention_model_run_days)
    with SessionLocal() as session:
        result = session.execute(
            update(ModelRun)
            .where(ModelRun.created_at < cutoff, ModelRun.output_json.is_not(None))
            .values(output_json=None)
        )
        session.commit()
    return int(result.rowcount or 0)


def purge_audit_logs() -> int:
    settings = get_settings()
    cutoff = datetime.now(UTC) - timedelta(days=settings.retention_audit_days)
    with SessionLocal() as session:
        result = session.execute(delete(AuditLog).where(AuditLog.created_at < cutoff))
        session.commit()
    return int(result.rowcount or 0)


def check_rag_windows() -> str | None:
    settings = get_settings()
    if settings.rag_mode.lower() != "wgh":
        return None
    client = redis.Redis.from_url(settings.redis_url)
    try:
        if not client.set("scheduler:rag-check", "1", nx=True, ex=600):
            return None
    except redis.RedisError:
        return None
    try:
        from app.integration.wgh_rag import WghRagClient

        models = WghRagClient(settings).list_models()
        if settings.wgh_rag_judge_model not in models:
            logger.error("rag_window_missing", model=settings.wgh_rag_judge_model)
            return "unavailable"
        return "ok"
    except Exception:
        logger.exception("rag_window_check_failed")
        return "unavailable"


def tick() -> None:
    settings = get_settings()
    recover_stale_tasks()
    requeue_stuck_queued()
    purge_expired_videos()
    purge_model_outputs()
    purge_audit_logs()
    check_rag_windows()
    with SessionLocal() as session:
        from app.orchestrator.callbacks import deliver_pending

        try:
            deliver_pending(session, settings)
        except Exception:
            session.rollback()
            logger.exception("callback_delivery_failed")


def main() -> None:
    configure_logging(get_settings().log_level)
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    from app.orchestrator.stream_supervisor import StreamSupervisor

    supervisor = StreamSupervisor()
    supervisor.start()
    logger.info("scheduler_started")
    while _running:
        try:
            tick()
        except Exception:
            logger.exception("scheduler_tick_failed")
        for _ in range(60):
            if not _running:
                break
            time.sleep(1)
    supervisor.stop()
    supervisor.join(timeout=5)
    logger.info("scheduler_stopped")


if __name__ == "__main__":
    main()
