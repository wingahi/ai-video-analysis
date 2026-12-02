from __future__ import annotations

import dramatiq
from dramatiq.brokers.redis import RedisBroker

from app.config.settings import get_settings

_broker: RedisBroker | None = None


def get_broker() -> RedisBroker:
    global _broker
    if _broker is None:
        _broker = RedisBroker(url=get_settings().redis_url)
        dramatiq.set_broker(_broker)
    return _broker
