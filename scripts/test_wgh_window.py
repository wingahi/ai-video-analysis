#!/usr/bin/env python3
"""用 wgh-rag 官方 Python SDK 联调指定聊天窗口（默认 wgh-window-44）。

默认行为：
  1. 调 GET /v1/models 列出模型，并确认目标 model 存在；
  2. 用一条与规则判定相关的提示词调 POST /v1/chat/completions；
  3. 打印请求参数、耗时、返回正文、usage、wgh_session_id 与引用（若响应中有）；
  4. 失败时打印 HTTP 状态码、error.type / error.code / error.message 及响应体。

SDK 优先使用 ai-video-analysis 同级目录的 wgh-rag-system/sdk/python/wgh_rag_client.py；
若该 SDK 不可用，则自动退回 REST（/v1/models、/v1/chat/completions）实现，接口行为保持一致。
本脚本不会修改 wgh-rag-system 仓库。

用法：
  WGH_RAG_API_KEY=wgh_sk_xxx python3 scripts/test_wgh_window.py
  python3 scripts/test_wgh_window.py --api-key wgh_sk_xxx --model wgh-window-44
  python3 scripts/test_wgh_window.py --stream --json
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional
from urllib.parse import urlparse

DEFAULT_PROMPT = (
    "依据知识库，社区内容判定中哪些情形属于广告违规？"
    "请列出判定要点，并说明依据来源。"
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SDK_PATH = REPO_ROOT.parent / "wgh-rag-system" / "sdk" / "python"
CITATION_KEYS = ("citations", "citation", "references", "reference", "sources", "source", "documents", "contexts")


# ---------------------------------------------------------------------------
# REST 兜底实现（仅当 SDK 不可用时使用，返回结构与 SDK 保持一致）
# ---------------------------------------------------------------------------


class RestError(Exception):
    def __init__(self, status: int, body: str):
        super().__init__(body)
        self.status = status
        self.body = body
        self.type = ""
        self.code = ""
        self.message = body
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            return
        detail = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(detail, dict):
            self.message = str(detail.get("message", ""))
            self.type = str(detail.get("type", ""))
            self.code = str(detail.get("code", ""))


class RestClient:
    """与 WghRagClient 对齐的最小 REST 客户端。"""

    def __init__(self, api_key: str, base_url: str, timeout: float = 300.0):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.models = self._Models(self)
        self.chat = self._Chat(self)

    def _headers(self, accept: str = "application/json") -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": accept,
        }

    def _json(self, method: str, path: str, payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.base_url + path, data=data, headers=self._headers(), method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            raise RestError(error.code, error.read().decode("utf-8", "replace")) from None
        except urllib.error.URLError as error:
            err = RestError(0, f"无法连接服务: {error.reason}")
            err.type, err.code = "connection_error", "unreachable"
            raise err from None

    def _stream(self, path: str, payload: Dict[str, Any]) -> Iterator[Dict[str, Any]]:
        parsed = urlparse(self.base_url)
        conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        connection = conn_cls(parsed.netloc, timeout=self.timeout)
        target = f"{parsed.path.rstrip('/')}{path}"
        try:
            connection.request(
                "POST",
                target,
                body=json.dumps(payload).encode("utf-8"),
                headers=self._headers(accept="text/event-stream"),
            )
            response = connection.getresponse()
            if response.status >= 400:
                raise RestError(response.status, response.read().decode("utf-8", "replace"))
            for raw_line in response:
                line = raw_line.decode("utf-8").strip()
                if not line.startswith("data:"):
                    continue
                data = line[len("data:"):].strip()
                if data == "[DONE]":
                    break
                if data:
                    yield json.loads(data)
        finally:
            connection.close()

    class _Models:
        def __init__(self, client: "RestClient"):
            self._client = client

        def list(self) -> Dict[str, Any]:
            return self._client._json("GET", "/models", None)

    class _Chat:
        def __init__(self, client: "RestClient"):
            self._client = client

        def create(self, *, model: str, messages: List[Dict[str, Any]], stream: bool = False,
                   session_id: Optional[int] = None, **kwargs: Any) -> Any:
            payload: Dict[str, Any] = {"model": model, "messages": messages, "stream": stream}
            if session_id is not None:
                payload["session_id"] = session_id
            payload.update(kwargs)
            if stream:
                return self._client._stream("/chat/completions", payload)
            return self._client._json("POST", "/chat/completions", payload)


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------


def normalize_base_url(value: str) -> str:
    """SDK 的 base_url 需要包含 /v1；这里对 http://host:port 自动补全。"""
    url = value.strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"base_url 不合法: {value!r}（示例：http://localhost:8080）")
    if parsed.path.rstrip("/") in ("", "/"):
        url = f"{parsed.scheme}://{parsed.netloc}/v1"
    return url


def mask_key(key: str) -> str:
    return key[:12] + "***" + key[-4:] if len(key) > 20 else "***"


def load_client(sdk_path: Path, api_key: str, base_url: str, timeout: float) -> tuple[Any, str]:
    """优先加载官方 SDK；失败则退回 REST 实现。"""
    if sdk_path.is_dir():
        sys.path.insert(0, str(sdk_path))
        try:
            from wgh_rag_client import WghRagClient  # type: ignore

            return WghRagClient(api_key=api_key, base_url=base_url, timeout=timeout), f"SDK ({sdk_path})"
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] 加载 SDK 失败，改用 REST 兜底：{exc}", file=sys.stderr)
    else:
        print(f"[warn] 未找到 SDK 目录 {sdk_path}，改用 REST 兜底", file=sys.stderr)
    return RestClient(api_key=api_key, base_url=base_url, timeout=timeout), "REST 兜底"


def extract_citations(payload: Any) -> List[Any]:
    """在响应/分块里查找引用类字段（不依赖具体字段名）。"""
    found: List[Any] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key.lower() in CITATION_KEYS and value:
                    found.append({"field": key, "value": value})
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    return found


def print_error(exc: BaseException) -> None:
    status = getattr(exc, "status", None)
    err_type = getattr(exc, "type", "")
    code = getattr(exc, "code", "")
    message = getattr(exc, "message", str(exc))
    body = getattr(exc, "body", None)
    if body is None:
        body = json.dumps(
            {"error": {"message": message, "type": err_type, "code": code}},
            ensure_ascii=False,
        )
    print("\n[FAILED] 请求失败")
    print(f"  HTTP 状态: {status}")
    print(f"  error.type: {err_type or '-'}")
    print(f"  error.code: {code or '-'}")
    print(f"  message   : {message}")
    print(f"  响应体    : {body}")
    if "仅支持 API Key 鉴权" in message:
        print(
            "  诊断提示  : wgh 的 /v1/chat/completions 会校验认证主体名是否为 api_<keyId>，"
            "但 ApiKeyAuthenticationFilter 把 LoginUser.username 设成了 key.created_by（如 admin），"
            "导致 UI 创建的 Key 在 chat 接口固定 401；created_by 为空的 Key 可正常调用。"
        )


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description="用 wgh-rag SDK 测试指定聊天窗口")
    parser.add_argument("--base-url", default=os.getenv("WGH_RAG_BASE_URL", "http://localhost:8080"),
                        help="宿主机地址；可带或不带 /v1（默认取 WGH_RAG_BASE_URL）")
    parser.add_argument("--api-key", default=os.getenv("WGH_RAG_API_KEY", ""),
                        help="API Key（默认取 WGH_RAG_API_KEY）")
    parser.add_argument("--model", default=os.getenv("WGH_RAG_JUDGE_MODEL", "wgh-window-44"),
                        help="模型/聊天窗口（默认取 WGH_RAG_JUDGE_MODEL 或 wgh-window-44）")
    parser.add_argument("--prompt", default=DEFAULT_PROMPT, help="对话提示词")
    parser.add_argument("--session-id", type=int, default=None, help="复用已有会话（多轮）")
    parser.add_argument("--stream", action="store_true", help="使用 SSE 流式返回")
    parser.add_argument("--timeout", type=float, default=300.0, help="单次请求超时（秒）")
    parser.add_argument("--sdk-path", default=str(DEFAULT_SDK_PATH), help="wgh SDK 目录")
    parser.add_argument("--json", action="store_true", help="额外打印完整响应 JSON")
    args = parser.parse_args()

    if not args.api_key:
        print("错误：未提供 API Key。请设置 WGH_RAG_API_KEY 或传 --api-key。", file=sys.stderr)
        return 1

    try:
        base_url = normalize_base_url(args.base_url)
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1

    client, client_kind = load_client(Path(args.sdk_path), args.api_key, base_url, args.timeout)

    print("=" * 72)
    print("wgh-rag SDK 联调")
    print("=" * 72)
    print(f"客户端    : {client_kind}")
    print(f"base_url  : {base_url}")
    print(f"api_key   : {mask_key(args.api_key)}")
    print(f"model     : {args.model}")
    print(f"stream    : {args.stream}")

    # 1) 列模型
    print("\n[1/2] GET /v1/models")
    started = time.perf_counter()
    try:
        models = client.models.list()
        elapsed = time.perf_counter() - started
    except Exception as exc:  # noqa: BLE001
        print_error(exc)
        return 1

    items = models.get("data", []) if isinstance(models, dict) else []
    ids = [item.get("id") for item in items if isinstance(item, dict)]
    print(f"  耗时    : {elapsed:.2f}s")
    print(f"  模型数  : {len(ids)}")
    print(f"  模型列表: {json.dumps(ids, ensure_ascii=False)}")
    if args.model not in ids:
        print(f"\n[FAILED] 目标模型 {args.model} 不在 /v1/models 返回列表中")
        return 2
    print(f"  校验    : {args.model} 存在")

    # 2) 对话
    messages = [{"role": "user", "content": args.prompt}]
    print("\n[2/2] POST /v1/chat/completions")
    print(f"  请求参数: {json.dumps({'model': args.model, 'messages': messages, 'stream': args.stream, 'session_id': args.session_id}, ensure_ascii=False)}")

    started = time.perf_counter()
    first_token_at: Optional[float] = None
    try:
        result = client.chat.create(
            model=args.model,
            messages=messages,
            stream=args.stream,
            session_id=args.session_id,
        )
        if args.stream:
            parts: List[str] = []
            chunks = 0
            citations: List[Any] = []
            usage = None
            session_id = None
            for chunk in result:
                chunks += 1
                if first_token_at is None:
                    first_token_at = time.perf_counter() - started
                citations.extend(extract_citations(chunk))
                choices = chunk.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    text = delta.get("content")
                    if text:
                        parts.append(text)
                if chunk.get("usage"):
                    usage = chunk["usage"]
                if chunk.get("wgh_session_id") is not None:
                    session_id = chunk["wgh_session_id"]
            content = "".join(parts)
        else:
            content = ((result.get("choices") or [{}])[0].get("message") or {}).get("content", "")
            usage = result.get("usage")
            session_id = result.get("wgh_session_id")
            citations = extract_citations(result)
    except Exception as exc:  # noqa: BLE001
        print_error(exc)
        return 1

    elapsed = time.perf_counter() - started
    print(f"  总耗时  : {elapsed:.2f}s")
    if args.stream:
        print(f"  首字耗时: {first_token_at:.2f}s" if first_token_at is not None else "  首字耗时: -")
        print(f"  分块数  : {chunks}")
    print(f"  session : {session_id}")
    print(f"  usage   : {json.dumps(usage, ensure_ascii=False) if usage else '-'}（服务端说明为本地估算）")
    print("\n--- 返回正文 ---")
    print(content)
    print("--- 正文结束 ---")
    if citations:
        print("引用/出处字段:")
        print(json.dumps(citations, ensure_ascii=False, indent=2))
    else:
        print("引用/出处字段: 响应中未发现（当前 OpenAI 兼容响应只返回正文，不暴露 citation 结构）")
    if args.json:
        print("\n--- 完整响应 JSON ---")
        print(json.dumps(result, ensure_ascii=False, indent=2) if not args.stream else json.dumps({"chunks": chunks}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
