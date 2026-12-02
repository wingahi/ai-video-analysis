"""判定结果的引用与证据落地校验。

模型输出一律视为「自述」：规则引用必须对得上规则目录，证据必须回查窗口原文，
KB 引用等级只取决于规则引用是否真的出现在检索片段里。所有比对都先做
去空白 + 繁体转简体归一化，因为 ASR 经常输出繁体，而关键词/条款是简体。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import zhconv

from app.judge.schema import FindingOut, RuleRefOut

GROUNDED_IN_KB = "GROUNDED_IN_KB"
MODEL_CITED = "MODEL_CITED"
SEVERITY_RANK = {"LOW": 1, "MEDIUM": 2, "HIGH": 3}
EVIDENCE_KEYS = ("transcript", "ocrText")


def normalize(text: str | None) -> str:
    """去空白并转简体，用于中文逐字比对；空值返回空串。"""
    raw = "".join(str(text or "").split())
    if not raw:
        return ""
    return zhconv.convert(raw, "zh-cn")


def quote_in_rule(quote: str, rule: dict[str, Any]) -> bool:
    """引文必须是规则 citation/promptGuidance/title 的逐字片段。"""
    text = normalize(quote)
    if not text:
        return False
    source = normalize(
        "".join(str(rule.get(key) or "") for key in ("citation", "promptGuidance", "title"))
    )
    return text in source


def quote_in_kb(quote: str, snippets: list[str]) -> bool:
    """引文必须逐字出现在本次判定实际检索到的 KB 片段里。"""
    text = normalize(quote)
    if not text:
        return False
    for snippet in snippets:
        if text in normalize(snippet):
            return True
    return False


def rule_consistent(finding: FindingOut, rule: dict[str, Any]) -> bool:
    """category / subCategory / severity 必须与规则目录一致，severity 不得下调。"""
    if str(finding.category) != str(rule.get("category") or ""):
        return False
    rule_sub = str(rule.get("subCategory") or "")
    if rule_sub and finding.subCategory and str(finding.subCategory) != rule_sub:
        return False
    rule_severity = str(rule.get("severity") or "LOW")
    return SEVERITY_RANK.get(finding.severity, 0) >= SEVERITY_RANK.get(rule_severity, 0)


def anchor_hit(rule: dict[str, Any], text: str) -> str | None:
    """字面锚点：窗口文本必须逐字命中 anyKeywords 或 positiveExamples。"""
    normalized = normalize(text)
    if not normalized:
        return None
    match = rule.get("match") or {}
    for keyword in match.get("anyKeywords") or []:
        token = normalize(keyword)
        if token and token in normalized:
            return f"keyword:{keyword}"
    for example in rule.get("positiveExamples") or []:
        token = normalize(example)
        if token and token in normalized:
            return "positiveExample"
    return None


def verify_evidence(
    raw: dict[str, Any], window_transcript: str | None, window_ocr: str | None
) -> tuple[dict[str, Any], dict[str, str]]:
    """回查模型自填证据：原文找不到的一律丢弃，并记录处理结果。"""
    sources = {"transcript": window_transcript, "ocrText": window_ocr}
    evidence = {key: value for key, value in raw.items() if key not in EVIDENCE_KEYS}
    status: dict[str, str] = {}
    window_text = {
        key: value for key, value in sources.items() if value
    }
    if window_text:
        evidence["windowText"] = window_text
    for key in EVIDENCE_KEYS:
        value = raw.get(key)
        if not value:
            status[key] = "ABSENT"
            continue
        if normalize(value) and normalize(value) in normalize(sources[key]):
            evidence[key] = value
            status[key] = "VERIFIED"
        else:
            status[key] = "DROPPED"
    return evidence, status


@dataclass
class ScreenedFinding:
    finding: FindingOut
    refs: list[RuleRefOut]
    verifications: list[str]
    evidence: dict[str, Any] = field(default_factory=dict)
    evidence_status: dict[str, str] = field(default_factory=dict)
    anchors: list[str] = field(default_factory=list)
    reject_eligible: bool = False


def screen_finding(
    *,
    finding: FindingOut,
    rule_index: dict[str, dict],
    window_transcript: str | None,
    window_ocr: str | None,
    kb_snippets: list[str],
    raw_evidence: dict[str, Any],
    strict: bool = True,
) -> ScreenedFinding | None:
    """把单条模型结论按门禁规则过滤；strict=False 复刻旧逻辑（仅白名单）。"""
    accepted: list[RuleRefOut] = []
    verifications: list[str] = []
    inconsistent = False
    for ref in finding.ruleRefs:
        rule = rule_index.get(ref.ruleId)
        if rule is None:
            continue
        if not strict:
            accepted.append(ref)
            verifications.append(MODEL_CITED)
            continue
        min_conf = float((rule.get("thresholds") or {}).get("minConfidence", 0.0))
        if finding.confidence + 1e-9 < min_conf:
            continue
        if not rule_consistent(finding, rule):
            inconsistent = True
            continue
        if not quote_in_rule(ref.quote, rule):
            continue
        accepted.append(ref)
        verifications.append(
            GROUNDED_IN_KB if quote_in_kb(ref.quote, kb_snippets) else MODEL_CITED
        )
    if inconsistent or not accepted:
        return None
    for ref in accepted:
        if not ref.title:
            ref.title = rule_index[ref.ruleId].get("title")

    evidence, status = (
        verify_evidence(raw_evidence, window_transcript, window_ocr)
        if strict
        else (dict(raw_evidence), {})
    )
    anchors: list[str] = []
    if strict:
        merged = f"{window_transcript or ''}\n{window_ocr or ''}"
        for ref in accepted:
            anchor = anchor_hit(rule_index[ref.ruleId], merged)
            if anchor:
                anchors.append(f"{ref.ruleId}:{anchor}")
    return ScreenedFinding(
        finding=finding,
        refs=accepted,
        verifications=verifications,
        evidence=evidence,
        evidence_status=status,
        anchors=anchors,
        reject_eligible=bool(anchors),
    )
