from __future__ import annotations

from typing import Any

from app.config.constants import E_INTERNAL

STATUS_BY_CODE: dict[str, int] = {
    "UNAUTHORIZED": 401,
    "FORBIDDEN": 403,
    "NOT_FOUND": 404,
    "INVALID_REQUEST": 400,
    "VALIDATION_FAILED": 422,
    "IDEMPOTENCY_CONFLICT": 409,
    "RATE_LIMITED": 429,
    "REPORT_NOT_READY": 409,
    "EVIDENCE_NOT_FOUND": 404,
    "PAYLOAD_TOO_LARGE": 413,
    "UNSUPPORTED_MEDIA": 415,
    "TASK_NOT_RETRYABLE": 409,
    "RULE_PACK_INVALID": 422,
    "SOURCE_NOT_FOUND": 404,
    "RENDER_UNAVAILABLE": 503,
    "TASK_NOT_READY": 409,
    "SAMPLE_TASK_NOT_READY": 409,
    "CALIBRATION_INSUFFICIENT_SAMPLES": 422,
    "CALIBRATION_NOT_FOUND": 404,
    "EVAL_DATASET_EXISTS": 409,
    "EVAL_DATASET_EMPTY": 422,
    "EVAL_TASK_NOT_READY": 409,
    "EVAL_RUN_FAILED": 422,
    "EVAL_REPORT_NOT_FOUND": 404,
    E_INTERNAL: 500,
}


class AppError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code or STATUS_BY_CODE.get(code, 500)
        self.details = details or {}


class Unauthorized(AppError):
    def __init__(self, message: str = "missing or invalid token") -> None:
        super().__init__("UNAUTHORIZED", message)


class Forbidden(AppError):
    def __init__(self, required_scope: str) -> None:
        super().__init__("FORBIDDEN", f"scope {required_scope} is required")


class NotFound(AppError):
    def __init__(self, message: str = "resource not found") -> None:
        super().__init__("NOT_FOUND", message)
