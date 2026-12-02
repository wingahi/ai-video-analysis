from __future__ import annotations

import json
from typing import Any

SYSTEM_PROMPT = """你是内容合规判定助手。条款正文由外部知识库提供，只能依据输入 rulePack.rules 中给定的门禁目录与检索结果判断，不得编造条款或 ruleId。
必须输出单个 JSON 对象，字段为 findings、noFindingReason、ambiguity。
findings 中每条必须包含 category、subCategory、severity(HIGH/MEDIUM/LOW)、confidence(0-1)、
startMs、endMs、ruleRefs、explanation。
ruleRefs 至少一条，ruleId 必须来自 rulePack.rules 中真实存在的 ruleId，quote 必须逐字摘自
对应规则的 citation 或 promptGuidance，不得改写或拼接。
category 与 subCategory 必须与所引用规则一致；severity 不得低于规则定义的 severity。
判定必须严格对照规则的 promptGuidance 与正反例：命中正例语义才输出 finding，
符合反例（科普、警示、引用法条、已脱敏）时不得输出 finding。
confidence 低于该规则 thresholds.minConfidence 时不要输出该条 finding。
多条规则同时命中时按规则分别输出 findings，不要合并。
证据必须来自 window.transcript、window.ocrText、window.visualFlags、window.signals，不得虚构画面或人物。
transcript 与 ocrText 必须逐字摘自 window 对应字段，不得改写、翻译、繁简转换或拼接；无法逐字引用时留空。
不得输出 Markdown、代码块或额外文本。无法判断时 findings 为空并填写 noFindingReason。"""


def build_messages(task_id: str, window_payload: dict[str, Any]) -> list[dict[str, str]]:
    rule_pack = window_payload.get("rulePack") or {}
    user = {
        "taskId": task_id,
        "instruction": (
            "根据 rulePack 中的规则逐条判定当前视频窗口是否存在违规；"
            "只引用 rulePack.rules 内的 ruleId，并给出窗口内的文本/信号证据。"
        ),
        "rulePackId": rule_pack.get("rulePackId"),
        "rulePackVersion": rule_pack.get("version"),
        "window": window_payload,
    }
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
    ]
