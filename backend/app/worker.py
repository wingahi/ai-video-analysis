from __future__ import annotations

import dramatiq

from app.observability.logging import configure_logging, get_logger
from app.orchestrator.broker import get_broker
from app.orchestrator.stage_runner import execute_stage

broker = get_broker()
# 声明路由使用的队列；dramatiq worker 只消费已声明的队列，--queues 仅做白名单过滤
for _queue in ("tasks.cpu", "tasks.gpu"):
    broker.declare_queue(_queue)
logger = get_logger(__name__)


@dramatiq.actor(actor_name="run_stage", max_retries=0, time_limit=46 * 60 * 1000)
def run_stage(task_id: str, stage: str, attempt: int = 1) -> None:
    execute_stage(task_id, stage, attempt)


def main() -> None:
    configure_logging()
    logger.info("worker_started")


if __name__ == "__main__":
    main()
