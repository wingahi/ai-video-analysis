from __future__ import annotations

from app.config.constants import GPU_STAGES
from app.config.settings import Settings, get_settings
from app.orchestrator.broker import get_broker

CPU_QUEUE = "tasks.cpu"
ACTOR_NAME = "run_stage"


class TaskQueue:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _queue_for(self, stage: str) -> str:
        if stage in GPU_STAGES and self._settings.gpu_worker_enabled:
            return self._settings.gpu_queue
        return CPU_QUEUE

    def enqueue_stage(self, task_id: str, stage: str, attempt: int = 1) -> None:
        from dramatiq import Message

        if attempt > 1:
            import redis

            try:
                redis.Redis.from_url(self._settings.redis_url).delete(
                    f"lock:task:{task_id}:{stage}"
                )
            except Exception:
                pass
        get_broker().enqueue(
            Message(
                queue_name=self._queue_for(stage),
                actor_name=ACTOR_NAME,
                args=(task_id, stage, attempt),
                kwargs={},
                options={"max_retries": 0},
            )
        )


_queue: TaskQueue | None = None


def get_task_queue() -> TaskQueue:
    global _queue
    if _queue is None:
        _queue = TaskQueue(get_settings())
    return _queue
