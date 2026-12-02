from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config.settings import Settings


class RagError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 0, retryable: bool = False) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


@dataclass
class ChatResult:
    content: str
    session_id: str | None
    tokens_in: int
    tokens_out: int
    latency_ms: int
    sources: list[dict[str, Any]] = field(default_factory=list)


class WghRagClient:
    def __init__(self, settings: Settings) -> None:
        self._base_url = settings.wgh_rag_base_url.rstrip("/")
        self._api_key = settings.wgh_rag_api_key
        self._timeout = settings.wgh_rag_timeout_seconds

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        model: str,
        session_id: str | None = None,
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> ChatResult:
        payload: dict[str, Any] = {"model": model, "messages": messages, "stream": False}
        if session_id:
            payload["session_id"] = session_id
        if response_format:
            payload["response_format"] = response_format
        if temperature is not None:
            payload["temperature"] = temperature
        try:
            with httpx.Client(timeout=self._timeout) as client:
                response = client.post(
                    f"{self._base_url}/chat/completions", headers=self._headers, json=payload
                )
        except httpx.HTTPError as exc:
            raise RagError(f"rag transport error: {exc}", retryable=True) from exc

        if response.status_code == 429:
            raise RagError("rag rate limited", status_code=429, retryable=True)
        if response.status_code >= 500:
            raise RagError(
                f"rag upstream error {response.status_code}",
                status_code=response.status_code,
                retryable=True,
            )
        if response.status_code >= 400:
            raise RagError(
                f"rag request error {response.status_code}: {response.text[:300]}",
                status_code=response.status_code,
                retryable=False,
            )

        data = response.json()
        choices = data.get("choices") or []
        if not choices:
            raise RagError("rag returned no choices")
        message = choices[0].get("message") or {}
        content = message.get("content") or ""
        usage = data.get("usage") or {}
        session = (
            data.get("session_id")
            or response.headers.get("X-Wgh-Session-Id")
            or response.headers.get("X-Session-Id")
        )
        return ChatResult(
            content=content,
            session_id=session,
            tokens_in=int(usage.get("prompt_tokens") or 0),
            tokens_out=int(usage.get("completion_tokens") or 0),
            latency_ms=int(float(data.get("latency_ms") or 0)),
            sources=[
                item for item in (data.get("wgh_sources") or []) if isinstance(item, dict)
            ],
        )

    def list_models(self) -> list[str]:
        try:
            with httpx.Client(timeout=min(self._timeout, 15)) as client:
                response = client.get(f"{self._base_url}/models", headers=self._headers)
        except httpx.HTTPError as exc:
            raise RagError(f"rag transport error: {exc}", retryable=True) from exc
        if response.status_code != 200:
            raise RagError(f"models endpoint returned {response.status_code}")
        data = response.json()
        return [str(item.get("id")) for item in data.get("data", []) if item.get("id")]
