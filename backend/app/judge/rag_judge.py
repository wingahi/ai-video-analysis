from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.integration.wgh_rag import ChatResult, RagError, WghRagClient
from app.judge.prompt import build_messages
from app.judge.schema import FindingOut, JudgeOutput


class JudgeParseError(RuntimeError):
    pass


@dataclass
class WindowRun:
    output: JudgeOutput | None
    chat: ChatResult | None
    error: str | None = None
    model: str | None = None
    sources: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class AggregatedFinding:
    finding: FindingOut
    votes: int
    valid_runs: int
    agreement: float | None
    segment_id: str | None
    evidence: dict[str, Any] = field(default_factory=dict)
    sources: list[dict[str, Any]] = field(default_factory=list)


def parse_output(content: str) -> JudgeOutput:
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise JudgeParseError("no JSON object in content")
    try:
        payload = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise JudgeParseError("invalid JSON") from exc
    try:
        return JudgeOutput.model_validate(payload)
    except ValidationError as exc:
        raise JudgeParseError("JSON does not match judge schema") from exc


def _perturb_window(window: dict[str, Any], index: int) -> dict[str, Any]:
    """按轮次旋转规则呈现顺序，打破「同一提示词同一顺序」的采样相关性。"""
    pack = dict(window.get("rulePack") or {})
    rules = list(pack.get("rules") or [])
    if index and len(rules) > 1:
        shift = index % len(rules)
        rules = rules[shift:] + rules[:shift]
    pack["rules"] = rules
    payload = dict(window)
    payload["rulePack"] = pack
    return payload


def judge_window(
    client: WghRagClient,
    *,
    task_id: str,
    model: str,
    window: dict[str, Any],
    runs: int,
    models: list[str] | None = None,
    temperature: float | None = None,
) -> list[WindowRun]:
    """多轮判定；轮次之间轮换模型配置并扰动规则顺序，降低重复同一错误的概率。"""
    model_sequence = [item for item in (models or []) if item] or [model]
    results: list[WindowRun] = []
    for index in range(runs):
        run_model = model_sequence[index % len(model_sequence)]
        messages = build_messages(task_id, _perturb_window(window, index))
        try:
            chat = client.chat(messages, model=run_model, temperature=temperature)
        except RagError as exc:
            results.append(
                WindowRun(output=None, chat=None, error=str(exc), model=run_model)
            )
            continue
        try:
            output = parse_output(chat.content)
        except JudgeParseError as exc:
            results.append(
                WindowRun(output=None, chat=chat, error=str(exc), model=run_model)
            )
            continue
        results.append(
            WindowRun(
                output=output,
                chat=chat,
                model=run_model,
                sources=list(chat.sources),
            )
        )
    return results


def aggregate_window(
    results: list[WindowRun],
    *,
    window: dict[str, Any],
) -> list[AggregatedFinding]:
    valid = [item for item in results if item.output is not None]
    if not valid:
        return []
    runs_configured = len(results)
    threshold = 1 if runs_configured == 1 else math.ceil(runs_configured * 2 / 3)

    # 按 ruleId + severity 分桶：不同规则不再共享票数
    buckets: dict[tuple[str, str], list[tuple[FindingOut, list[dict[str, Any]]]]] = {}
    for result in valid:
        for finding in result.output.findings:  # type: ignore[union-attr]
            rule_ids = list(dict.fromkeys(ref.ruleId for ref in finding.ruleRefs)) or [""]
            for rule_id in rule_ids:
                buckets.setdefault((rule_id, finding.severity), []).append(
                    (finding, result.sources)
                )

    aggregated: list[AggregatedFinding] = []
    for (rule_id, _), items in buckets.items():
        votes = len(items)
        if votes < threshold:
            continue
        base, sources = max(items, key=lambda pair: pair[0].confidence)
        if rule_id:
            refs = [ref for ref in base.ruleRefs if ref.ruleId == rule_id]
            if refs:
                base = base.model_copy(update={"ruleRefs": refs})
        agreement = None if runs_configured == 1 else round(votes / runs_configured, 3)
        evidence: dict[str, Any] = {
            "transcript": base.transcript,
            "ocrText": base.ocrText,
            "segmentRef": base.segmentRef or window.get("segmentId"),
            "tsMs": base.tsMs if base.tsMs is not None else window.get("startMs"),
        }
        if window.get("keyframeKey"):
            evidence["keyframes"] = [window["keyframeKey"]]
        aggregated.append(
            AggregatedFinding(
                finding=base,
                votes=votes,
                valid_runs=runs_configured,
                agreement=agreement,
                segment_id=window.get("segmentId"),
                evidence={key: value for key, value in evidence.items() if value is not None},
                sources=sources,
            )
        )
    return aggregated
