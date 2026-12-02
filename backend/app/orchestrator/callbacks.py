from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config.settings import Settings
from app.integration import webhook
from app.integration.webhook_keys import WebhookKeyService
from app.observability.logging import get_logger
from app.storage.ids import new_id
from app.storage.models import AnalysisTask, CallbackDelivery, Report

logger = get_logger(__name__)

BACKOFF_SECONDS = [10, 30, 120, 600, 1800]
MAX_ATTEMPTS = len(BACKOFF_SECONDS)


def event_type_for(task: AnalysisTask) -> str:
    return {
        "COMPLETED": "task.completed",
        "FAILED": "task.failed",
    }.get(task.status, "task.updated")


def event_body(task: AnalysisTask, report: Report | None) -> dict:
    return {
        "eventId": new_id("evt"),
        "eventType": event_type_for(task),
        "taskId": task.id,
        "status": task.status,
        "summary": report.summary if report is not None else task.error_msg,
        "reportUrl": f"/api/v1/tasks/{task.id}/report",
        "occurredAt": datetime.now(UTC).isoformat(),
    }


def enqueue_task_event(session: Session, task: AnalysisTask) -> CallbackDelivery | None:
    if not task.callback_url:
        return None
    delivery = CallbackDelivery(
        id=new_id("cb"),
        task_id=task.id,
        event_id=new_id("evt"),
        url=task.callback_url,
        status="PENDING",
        attempts=0,
    )
    session.add(delivery)
    return delivery


def deliver_delivery(session: Session, delivery: CallbackDelivery, settings: Settings) -> bool:
    task = session.get(AnalysisTask, delivery.task_id)
    if task is None:
        delivery.status = "DEAD"
        delivery.last_error = "task not found"
        return False
    report = session.scalar(select(Report).where(Report.task_id == task.id))
    payload = event_body(task, report)
    payload["eventId"] = delivery.event_id
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    delivery.attempts += 1
    try:
        keys = WebhookKeyService(settings).active_keys(session, task.tenant_id)
        if not keys:
            raise RuntimeError("no active webhook key")
        primary = next((item for item in keys if item.is_primary), keys[0])
        webhook.deliver(
            url=delivery.url,
            body=body,
            event_id=delivery.event_id,
            event_type=payload["eventType"],
            settings=settings,
            tenant_id=task.tenant_id,
            key_id=primary.key_id,
            secret=primary.secret,
        )
        delivery.status = "SUCCESS"
        delivery.last_error = None
        delivery.next_retry_at = None
        return True
    except Exception as exc:
        delivery.last_error = str(exc)[:500]
        if delivery.attempts >= MAX_ATTEMPTS:
            delivery.status = "DEAD"
            delivery.next_retry_at = None
        else:
            delivery.status = "RETRYING"
            delay = BACKOFF_SECONDS[delivery.attempts - 1]
            delivery.next_retry_at = datetime.now(UTC) + timedelta(seconds=delay)
        logger.warning(
            "webhook_delivery_failed",
            delivery_id=delivery.id,
            attempts=delivery.attempts,
            error=delivery.last_error,
        )
        return False


def deliver_pending(session: Session, settings: Settings, limit: int = 20) -> int:
    now = datetime.now(UTC)
    rows = list(
        session.scalars(
            select(CallbackDelivery)
            .where(
                CallbackDelivery.status.in_(["PENDING", "RETRYING"]),
                (CallbackDelivery.next_retry_at.is_(None))
                | (CallbackDelivery.next_retry_at <= now),
            )
            .order_by(CallbackDelivery.created_at)
            .limit(limit)
        )
    )
    sent = 0
    for delivery in rows:
        if deliver_delivery(session, delivery, settings):
            sent += 1
    session.commit()
    return sent
