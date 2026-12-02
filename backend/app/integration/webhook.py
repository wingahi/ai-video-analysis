from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime

import httpx

from app.config.settings import Settings


def sign(secret: str, timestamp: str, body: bytes) -> str:
    payload = f"{timestamp}.".encode() + body
    return hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()


def deliver(
    *,
    url: str,
    body: bytes,
    event_id: str,
    event_type: str,
    settings: Settings,
    tenant_id: str,
    key_id: str,
    secret: str,
) -> None:
    timestamp = str(int(datetime.now(UTC).timestamp()))
    headers = {
        "Content-Type": "application/json",
        "X-Event-Id": event_id,
        "X-Event-Type": event_type,
        "X-Key-Id": key_id,
        "X-Timestamp": timestamp,
        "X-Signature": f"sha256={sign(secret, timestamp, body)}",
        "X-Tenant-Id": tenant_id,
        "User-Agent": "aiva-webhook/1.0",
    }
    with httpx.Client(timeout=settings.webhook_timeout_seconds) as client:
        response = client.post(url, content=body, headers=headers)
    if response.status_code >= 300:
        raise RuntimeError(f"webhook returned {response.status_code}")
