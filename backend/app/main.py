from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app import __version__
from app.api.errors import AppError
from app.api.middleware import REQUEST_ID_HEADER, RequestContextMiddleware
from app.api.routers import api_router
from app.config.settings import get_settings
from app.observability.logging import configure_logging, get_logger

logger = get_logger(__name__)


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", request.headers.get(REQUEST_ID_HEADER, ""))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    from starlette.concurrency import run_in_threadpool

    from app.config.capabilities import check_capabilities
    from app.observability.metrics import CAPABILITY_READY

    report = await run_in_threadpool(check_capabilities, settings)
    app.state.capabilities = report
    CAPABILITY_READY.set(1.0 if report.ready else 0.0)
    if not report.ready and not settings.skip_capability_check:
        logger.error("capability_check_failed", missing=report.missing, details=report.details)
        raise RuntimeError(
            "required capabilities are unavailable: " + ", ".join(report.missing)
        )
    if not report.ready:
        logger.warning("capability_check_skipped", missing=report.missing)

    app.state.rag_status = "mock" if settings.rag_mode.lower() == "mock" else "ok"
    if settings.auth_token_mode.strip().lower() == "parse_only":
        logger.warning(
            "auth_parse_only_enabled",
            detail="JWT signature and expiry are NOT verified; dev/test only",
        )
    logger.info(
        "app_started",
        env=settings.app_env,
        version=__version__,
        rag_mode=settings.rag_mode,
        auth_token_mode=settings.auth_token_mode,
        capabilities=report.ready,
    )
    yield
    logger.info("app_stopped")


def _register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "requestId": _request_id(request),
                "error": {"code": exc.code, "message": exc.message, "details": exc.details},
            },
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "requestId": _request_id(request),
                "error": {
                    "code": "VALIDATION_FAILED",
                    "message": "request validation failed",
                    "details": {"errors": exc.errors()},
                },
            },
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_error", path=request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "requestId": _request_id(request),
                "error": {"code": "INTERNAL_ERROR", "message": "internal server error"},
            },
        )


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="AI Video Person Analysis",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url=None,
    )
    app.add_middleware(RequestContextMiddleware)
    _register_exception_handlers(app)
    app.include_router(api_router)
    return app


app: Any = create_app()
