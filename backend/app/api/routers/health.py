from __future__ import annotations

import redis
from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from app import __version__
from app.config.capabilities import check_capabilities
from app.config.settings import get_settings
from app.observability.metrics import metrics_app
from app.storage.db import ping_database

router = APIRouter()


@router.get("/healthz", include_in_schema=False)
def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.get("/readyz", include_in_schema=False)
async def readyz(request: Request) -> JSONResponse:
    settings = get_settings()
    checks: dict[str, str] = {}

    try:
        await run_in_threadpool(ping_database)
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "error"

    try:
        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
        await run_in_threadpool(client.ping)
        checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "error"

    report = getattr(request.app.state, "capabilities", None)
    if report is None:
        report = await run_in_threadpool(check_capabilities, settings, deep=False)
        request.app.state.capabilities = report
    checks["capabilities"] = "ok" if report.ready else "missing"

    healthy = (
        checks["database"] == "ok"
        and checks["redis"] == "ok"
        and report.ready
    )
    content = {
        "status": "ok" if healthy else "unavailable",
        "checks": checks,
        "missing": list(report.missing),
        "details": dict(report.details),
        "authMode": settings.auth_token_mode,
        "authWarning": (
            "JWT parse_only: 签名与过期时间均未校验，仅限 dev/test"
            if settings.auth_token_mode.strip().lower() == "parse_only"
            else None
        ),
    }
    return JSONResponse(status_code=200 if healthy else 503, content=content)


router.add_route("/metrics", metrics_app, include_in_schema=False)
