from __future__ import annotations

from datetime import datetime
from typing import Any

from starlette.requests import Request


def envelope(request: Request, data: Any) -> dict[str, Any]:
    request_id = getattr(request.state, "request_id", "")
    return {"requestId": request_id, "data": data}


def iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None
