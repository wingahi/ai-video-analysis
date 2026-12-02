from __future__ import annotations

from app.config.constants import PROCESSING_STAGES

ALLOWED: dict[str, set[str]] = {
    "CREATED": {"QUEUED", "CANCELLED"},
    "QUEUED": set(PROCESSING_STAGES) | {"CANCELLED"},
    "INGESTING": {"PREPROCESSING", "FAILED", "CANCELLED"},
    "PREPROCESSING": {"TRANSCRIBING", "FAILED", "CANCELLED"},
    "TRANSCRIBING": {"PERCEIVING", "FAILED", "CANCELLED"},
    "PERCEIVING": {"RETRIEVING_RULES", "FAILED", "CANCELLED"},
    "RETRIEVING_RULES": {"JUDGING", "FAILED", "CANCELLED"},
    "JUDGING": {"AGGREGATING", "FAILED", "CANCELLED"},
    "AGGREGATING": {"COMPLETED", "FAILED", "CANCELLED"},
    "COMPLETED": set(),
    "FAILED": {"QUEUED"},
    "CANCELLED": set(),
}


class InvalidStateTransition(Exception):
    def __init__(self, current: str, target: str) -> None:
        super().__init__(f"invalid transition {current} -> {target}")
        self.current = current
        self.target = target


def can_transition(current: str, target: str) -> bool:
    return target in ALLOWED.get(current, set())
