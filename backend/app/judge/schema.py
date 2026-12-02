from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class RuleRefOut(BaseModel):
    ruleId: str
    title: str | None = None
    quote: str
    severity: Literal["HIGH", "MEDIUM", "LOW"] | None = None


class FindingOut(BaseModel):
    category: str
    subCategory: str | None = None
    severity: Literal["HIGH", "MEDIUM", "LOW"]
    confidence: float = Field(ge=0.0, le=1.0)
    startMs: int = Field(ge=0)
    endMs: int = Field(ge=0)
    personId: str | None = None
    transcript: str | None = None
    ocrText: str | None = None
    segmentRef: str | None = None
    tsMs: int | None = None
    ruleRefs: list[RuleRefOut] = Field(default_factory=list)
    explanation: str


class JudgeOutput(BaseModel):
    findings: list[FindingOut] = Field(default_factory=list)
    noFindingReason: str | None = None
    ambiguity: str | None = None
