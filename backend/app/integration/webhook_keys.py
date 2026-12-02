from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config.settings import Settings
from app.storage.models import WebhookKey


@dataclass
class ActiveKey:
    key_id: str
    secret: str
    is_primary: bool


class WebhookKeyService:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        raw = settings.webhook_encryption_key
        if raw:
            self._fernet = Fernet(raw.encode())
        else:
            digest = hashlib.sha256(settings.webhook_secret.encode()).digest()
            self._fernet = Fernet(base64.urlsafe_b64encode(digest))

    def _encrypt(self, secret: str) -> str:
        return self._fernet.encrypt(secret.encode()).decode()

    def _decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except InvalidToken as exc:
            raise RuntimeError("webhook secret cannot be decrypted") from exc

    def ensure_initial(self, session: Session, tenant_id: str) -> None:
        existing = session.scalar(
            select(WebhookKey).where(WebhookKey.tenant_id == tenant_id).limit(1)
        )
        if existing is not None:
            return
        session.add(
            WebhookKey(
                tenant_id=tenant_id,
                key_id="k0",
                secret_encrypted=self._encrypt(self._settings.webhook_secret),
                status="ACTIVE",
            )
        )
        session.flush()

    def active_keys(self, session: Session, tenant_id: str) -> list[ActiveKey]:
        self.ensure_initial(session, tenant_id)
        now = datetime.now(UTC)
        rows = list(
            session.scalars(
                select(WebhookKey)
                .where(WebhookKey.tenant_id == tenant_id)
                .order_by(WebhookKey.created_at.desc())
            )
        )
        result: list[ActiveKey] = []
        for row in rows:
            usable = row.status == "ACTIVE" or (
                row.status == "RETIRING" and row.overlap_until is not None and row.overlap_until > now
            )
            if usable:
                result.append(
                    ActiveKey(
                        key_id=row.key_id,
                        secret=self._decrypt(row.secret_encrypted),
                        is_primary=row.status == "ACTIVE",
                    )
                )
        return result

    def rotate(self, session: Session, tenant_id: str) -> tuple[str, str, datetime]:
        self.ensure_initial(session, tenant_id)
        now = datetime.now(UTC)
        overlap_until = now + timedelta(days=self._settings.webhook_key_rotation_days)
        rows = list(
            session.scalars(
                select(WebhookKey).where(WebhookKey.tenant_id == tenant_id)
            )
        )
        for row in rows:
            if row.status == "ACTIVE":
                row.status = "RETIRING"
                row.overlap_until = overlap_until
        key_id = f"k{secrets.token_hex(4)}"
        secret = secrets.token_urlsafe(32)
        session.add(
            WebhookKey(
                tenant_id=tenant_id,
                key_id=key_id,
                secret_encrypted=self._encrypt(secret),
                status="ACTIVE",
            )
        )
        session.flush()
        return key_id, secret, overlap_until
