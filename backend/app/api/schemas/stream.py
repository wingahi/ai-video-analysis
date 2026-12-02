from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, field_validator


class StreamCreateIn(BaseModel):
    url: str
    profile: Literal["fast", "standard", "deep"] = "standard"
    rulePackId: str | None = None
    segmentSeconds: int | None = None

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        if not value.startswith(("rtsp://", "http://", "https://")):
            raise ValueError("url must start with rtsp://, http:// or https://")
        return value

    @field_validator("segmentSeconds")
    @classmethod
    def _segment(cls, value: int | None) -> int | None:
        if value is not None and not 5 <= value <= 300:
            raise ValueError("segmentSeconds must be within 5..300")
        return value
