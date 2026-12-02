from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

import redis
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config.constants import FINAL_STATUSES, STAGE_PROGRESS, STAGE_TIMEOUT_SECONDS, next_stage
from app.config.settings import get_settings
from app.integration.object_store import get_object_store
from app.observability.logging import get_logger
from app.storage.db import SessionLocal
from app.storage.models import AnalysisTask, TaskStage

from app.orchestrator.stages import cleanup_workspace, get_handler
from app.orchestrator.state_machine import can_transition

logger = get_logger(__name__)


class RedisLock:
    def __init__(self, key: str, ttl_ms: int) -> None:
        self.key = key
        self.ttl_ms = ttl_ms
        self.token = uuid.uuid4().hex
        self._client = redis.Redis.from_url(get_settings().redis_url)

    def acquire(self) -> bool:
        return bool(self._client.set(self.key, self.token, nx=True, px=self.ttl_ms))

    def release(self) -> None:
        script = (
            "if redis.call('get', KEYS[1]) == ARGV[1] then "
            "return redis.call('del', KEYS[1]) else return 0 end"
        )
        try:
            self._client.eval(script, 1, self.key, self.token)
        except redis.RedisError:
            pass


def _heartbeat(task_id: str, stop: threading.Event) -> None:
    while not stop.wait(10):
        try:
            with SessionLocal() as session:
                session.execute(
                    update(AnalysisTask)
                    .where(AnalysisTask.id == task_id)
                    .values(heartbeat_at=datetime.now(UTC))
                )
                session.commit()
        except Exception:
            logger.warning("heartbeat_failed", task_id=task_id)


def execute_stage(task_id: str, stage: str, attempt: int = 1) -> None:
    settings = get_settings()
    session: Session = SessionLocal()
    lock = RedisLock(
        f"lock:task:{task_id}:{stage}",
        ttl_ms=(STAGE_TIMEOUT_SECONDS.get(stage, 45 * 60) + 60) * 1000,
    )
    try:
        task = session.get(AnalysisTask, task_id)
        if task is None or task.status in FINAL_STATUSES:
            return
        if task.cancel_requested:
            task.status = "CANCELLED"
            task.finished_at = datetime.now(UTC)
            session.commit()
            return
        try:
            acquired = lock.acquire()
        except redis.RedisError:
            logger.exception("lock_backend_unavailable", task_id=task_id, stage=stage)
            return
        if not acquired:
            return

        stop = threading.Event()
        beat = threading.Thread(target=_heartbeat, args=(task_id, stop), daemon=True)
        beat.start()
        row: TaskStage | None = None
        try:
            if task.status != stage and not can_transition(task.status, stage):
                raise RuntimeError(f"invalid transition {task.status} -> {stage}")

            task.status = stage
            task.current_stage = stage
            task.heartbeat_at = datetime.now(UTC)
            task.progress = STAGE_PROGRESS.get(stage, task.progress)
            row = session.scalar(
                select(TaskStage).where(
                    TaskStage.task_id == task_id,
                    TaskStage.stage == stage,
                    TaskStage.attempt == attempt,
                )
            )
            if row is None:
                row = TaskStage(task_id=task_id, stage=stage, attempt=attempt, status="RUNNING")
                session.add(row)
            row.status = "RUNNING"
            row.started_at = row.started_at or datetime.now(UTC)
            session.commit()

            work = Path("var/tmp") / task_id / stage
            work.mkdir(parents=True, exist_ok=True)
            get_handler(stage)(session, task, settings, get_object_store(), work)

            row.status = "SUCCESS"
            row.finished_at = datetime.now(UTC)
            task.progress = STAGE_PROGRESS.get(stage, task.progress)
            session.commit()

            if stage == "AGGREGATING":
                cleanup_workspace(task_id)
                return
            following = next_stage(stage)
            if following:
                from app.orchestrator.queue import get_task_queue

                try:
                    get_task_queue().enqueue_stage(task_id, following, 1)
                except Exception:
                    logger.exception(
                        "enqueue_next_failed", task_id=task_id, stage=following
                    )
        except Exception as exc:
            from app.orchestrator.errors import StageError

            session.rollback()
            logger.exception("stage_failed", task_id=task_id, stage=stage)
            code = exc.code if isinstance(exc, StageError) else "STAGE_FAILED"
            message = exc.message if isinstance(exc, StageError) else str(exc)
            from app.observability.metrics import TASK_FAILURES

            TASK_FAILURES.labels(code=code).inc()
            task = session.get(AnalysisTask, task_id)
            if task is not None:
                task.status = "FAILED"
                task.resume_stage = stage
                task.error_code = code
                task.error_msg = message[:500]
                task.heartbeat_at = datetime.now(UTC)
                task.finished_at = datetime.now(UTC)
            row = session.scalar(
                select(TaskStage).where(
                    TaskStage.task_id == task_id,
                    TaskStage.stage == stage,
                    TaskStage.attempt == attempt,
                )
            )
            if row is not None:
                row.status = "FAILED"
                row.finished_at = datetime.now(UTC)
                row.error_code = code
                row.error_msg = message[:500]
            session.commit()
        finally:
            stop.set()
            beat.join(timeout=1)
    finally:
        lock.release()
        session.close()
