from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, field_validator


class SourceIn(BaseModel):
    type: Literal["url", "object_key"]
    url: str | None = None
    objectKey: str | None = None

    @field_validator("url")
    @classmethod
    def _url_required(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith(("http://", "https://")):
            raise ValueError("url must start with http:// or https://")
        return value


class TaskCreateIn(BaseModel):
    source: SourceIn
    profile: Literal["fast", "standard", "deep"] = "standard"
    rulePackId: str | None = None
    priority: Literal["low", "normal", "high"] = "normal"
    language: str = "zh-CN"
    callbackUrl: str | None = None

    @field_validator("language")
    @classmethod
    def _language(cls, value: str) -> str:
        if value != "zh-CN":
            raise ValueError("only zh-CN is supported in P0")
        return value

    @field_validator("callbackUrl")
    @classmethod
    def _callback(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith("https://"):
            raise ValueError("callbackUrl must use https")
        return value
