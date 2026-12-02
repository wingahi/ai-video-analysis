from __future__ import annotations

from enum import StrEnum


class TaskStatus(StrEnum):
    CREATED = "CREATED"
    QUEUED = "QUEUED"
    INGESTING = "INGESTING"
    PREPROCESSING = "PREPROCESSING"
    TRANSCRIBING = "TRANSCRIBING"
    PERCEIVING = "PERCEIVING"
    RETRIEVING_RULES = "RETRIEVING_RULES"
    JUDGING = "JUDGING"
    AGGREGATING = "AGGREGATING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


PROCESSING_STAGES: tuple[str, ...] = (
    "INGESTING",
    "PREPROCESSING",
    "TRANSCRIBING",
    "PERCEIVING",
    "RETRIEVING_RULES",
    "JUDGING",
    "AGGREGATING",
)

STAGE_PROGRESS: dict[str, int] = {
    "INGESTING": 5,
    "PREPROCESSING": 20,
    "TRANSCRIBING": 45,
    "PERCEIVING": 70,
    "RETRIEVING_RULES": 75,
    "JUDGING": 95,
    "AGGREGATING": 98,
}

STAGE_TIMEOUT_SECONDS: dict[str, int] = {
    "INGESTING": 10 * 60,
    "PREPROCESSING": 15 * 60,
    "TRANSCRIBING": 20 * 60,
    "PERCEIVING": 30 * 60,
    "RETRIEVING_RULES": 3 * 60,
    "JUDGING": 45 * 60,
    "AGGREGATING": 5 * 60,
}

GPU_STAGES: frozenset[str] = frozenset({"TRANSCRIBING", "PERCEIVING"})

# 终态：不再执行任何阶段；FAILED 可通过 retry 重新入队。
FINAL_STATUSES: frozenset[str] = frozenset({"COMPLETED", "FAILED", "CANCELLED"})

STAGE_STATUSES: tuple[str, ...] = ("PENDING", "RUNNING", "SUCCESS", "FAILED", "SKIPPED")

PROFILES: tuple[str, ...] = ("fast", "standard", "deep")
PRIORITIES: tuple[str, ...] = ("low", "normal", "high")

DECISIONS: tuple[str, ...] = ("PASS", "REVIEW", "REJECT")
SEVERITIES: tuple[str, ...] = ("HIGH", "MEDIUM", "LOW")
GRADES: tuple[str, ...] = ("A", "B", "C", "D")
DIMENSIONS: tuple[str, ...] = ("visual", "audio", "performance", "expression", "production")

DEFAULT_DIMENSION_WEIGHTS: dict[str, float] = {
    "visual": 0.20,
    "audio": 0.15,
    "performance": 0.25,
    "expression": 0.25,
    "production": 0.15,
}

GRADE_THRESHOLDS: dict[str, float] = {"A": 85.0, "B": 70.0, "C": 55.0}

SCOPES: tuple[str, ...] = ("tasks:write", "tasks:read", "videos:delete", "admin")

DEFAULT_RULE_PACKS: tuple[dict[str, str], ...] = (
    {"id": "rp_community_v1", "name": "通用社区"},
    {"id": "rp_ecommerce_v1", "name": "电商广告"},
)

VISUAL_FLAG_TYPES: tuple[str, ...] = ("SKIN_EXPOSURE", "RAPID_MOTION", "WEAPON_LIKE")

STREAM_STATUSES: tuple[str, ...] = ("ACTIVE", "STOPPED", "ERROR")
STREAM_SEGMENT_STATUSES: tuple[str, ...] = ("PENDING", "INGESTED", "FAILED")

# error codes: API envelope
E_UNAUTHORIZED = "UNAUTHORIZED"
E_FORBIDDEN = "FORBIDDEN"
E_NOT_FOUND = "NOT_FOUND"
E_INVALID_REQUEST = "INVALID_REQUEST"
E_VALIDATION_FAILED = "VALIDATION_FAILED"
E_IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
E_RATE_LIMITED = "RATE_LIMITED"
E_REPORT_NOT_READY = "REPORT_NOT_READY"
E_EVIDENCE_NOT_FOUND = "EVIDENCE_NOT_FOUND"
E_PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
E_UNSUPPORTED_MEDIA = "UNSUPPORTED_MEDIA"
E_TASK_NOT_RETRYABLE = "TASK_NOT_RETRYABLE"
E_INTERNAL = "INTERNAL_ERROR"
E_SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"

# error codes: task/stage failures. 能力缺失或处理失败一律失败，不产出部分报告。
E_SOURCE_MISSING = "SOURCE_MISSING"
E_MEDIA_PROCESSING_FAILED = "MEDIA_PROCESSING_FAILED"
E_NO_AUDIO_STREAM = "NO_AUDIO_STREAM"
E_ASR_UNAVAILABLE = "ASR_UNAVAILABLE"
E_ASR_FAILED = "ASR_FAILED"
E_VISION_UNAVAILABLE = "VISION_UNAVAILABLE"
E_VISION_FAILED = "VISION_FAILED"
E_NO_PERSON_DETECTED = "NO_PERSON_DETECTED"
E_OCR_UNAVAILABLE = "OCR_UNAVAILABLE"
E_OCR_FAILED = "OCR_FAILED"
E_NO_JUDGE_WINDOWS = "NO_JUDGE_WINDOWS"
E_RAG_UNAVAILABLE = "RAG_UNAVAILABLE"
E_RAG_OUTPUT_INVALID = "RAG_OUTPUT_INVALID"
E_RULE_PACK_SNAPSHOT_INVALID = "RULE_PACK_SNAPSHOT_INVALID"
E_QUALITY_METRICS_MISSING = "QUALITY_METRICS_MISSING"
E_STAGE_FAILED = "STAGE_FAILED"
E_WORKER_LOST = "WORKER_LOST"
E_STREAM_SOURCE_UNAVAILABLE = "STREAM_SOURCE_UNAVAILABLE"
E_STREAM_SEGMENT_FAILED = "STREAM_SEGMENT_FAILED"


def next_stage(stage: str) -> str | None:
    try:
        index = PROCESSING_STAGES.index(stage)
    except ValueError:
        return None
    if index + 1 >= len(PROCESSING_STAGES):
        return None
    return PROCESSING_STAGES[index + 1]
