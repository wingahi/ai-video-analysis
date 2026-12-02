"""判定反例集回归与 minConfidence 校准。

用法（在 backend 目录）：
    set -a; source ../deploy/.env; set +a
    .venv/bin/python scripts/calibrate_judge.py --cases eval/judge_cases.jsonl

脚本对同一批模型输出分别跑「旧逻辑」与「新逻辑」，输出误判率对比，
并按反例集上各规则的最高置信度生成 app/judge/calibrated_thresholds.py。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.integration.wgh_rag import WghRagClient  # noqa: E402
from app.judge.grounding import screen_finding  # noqa: E402
from app.judge.rag_judge import WindowRun, aggregate_window, judge_window  # noqa: E402
from app.judge.rule_catalog import default_pack, pack_config  # noqa: E402


def load_cases(path: Path) -> list[dict[str, Any]]:
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        cases.append(json.loads(line))
    return cases


def build_window(pack: dict[str, Any], case: dict[str, Any], index: int) -> dict[str, Any]:
    config = pack_config(pack)
    return {
        "segmentId": f"seg_eval_{index:02d}",
        "startMs": 0,
        "endMs": 10000,
        "transcript": case.get("transcript"),
        "ocrText": case.get("ocrText"),
        "visualFlags": case.get("visualFlags") or [],
        "signals": {"persons": case.get("persons") or []},
        "keyframeKey": None,
        "rulePack": {
            "rulePackId": pack["id"],
            "name": pack["name"],
            "version": pack["version"],
            "scope": config.get("scope"),
            "thresholds": config.get("thresholds"),
            "rules": config["rules"],
        },
    }


def evaluate(
    results: list[WindowRun],
    window: dict[str, Any],
    rule_index: dict[str, dict],
    *,
    strict: bool,
) -> tuple[list[str], list[str]]:
    """返回 (命中的 ruleId 列表, 自动 REJECT 的 ruleId 列表)。"""
    hits: list[str] = []
    rejects: list[str] = []
    for aggregated in aggregate_window(results, window=window):
        finding = aggregated.finding
        snippets = [
            str(item.get("content") or item.get("snippet") or "")
            for item in aggregated.sources
            if item.get("content") or item.get("snippet")
        ]
        screened = screen_finding(
            finding=finding,
            rule_index=rule_index,
            window_transcript=window.get("transcript"),
            window_ocr=window.get("ocrText"),
            kb_snippets=snippets,
            raw_evidence=aggregated.evidence,
            strict=strict,
        )
        if screened is None:
            continue
        hits.extend(ref.ruleId for ref in screened.refs)
        reject_ok = (
            finding.severity == "HIGH"
            and aggregated.agreement is not None
            and aggregated.agreement >= 0.66
            and (screened.reject_eligible if strict else True)
        )
        if reject_ok:
            rejects.extend(ref.ruleId for ref in screened.refs)
    return hits, rejects


def raw_confidences(
    results: list[WindowRun], rule_index: dict[str, dict]
) -> dict[str, float]:
    """单条样本上每条规则出现过的最高模型置信度。"""
    best: dict[str, float] = {}
    for result in results:
        if result.output is None:
            continue
        for finding in result.output.findings:
            for ref in finding.ruleRefs:
                if ref.ruleId not in rule_index:
                    continue
                best[ref.ruleId] = max(best.get(ref.ruleId, 0.0), finding.confidence)
    return best


def summarize(label: str, total: int, bad: int, rejects: int) -> dict[str, Any]:
    return {
        "label": label,
        "cases": total,
        "misjudged": bad,
        "misjudgeRate": round(bad / total, 4) if total else 0.0,
        "autoRejects": rejects,
    }


def write_thresholds(
    overrides: dict[str, float], evaluation: dict[str, Any], path: Path
) -> None:
    lines = [
        '"""由 scripts/calibrate_judge.py 基于反例集回归生成，勿手改。',
        "",
        "MIN_CONFIDENCE_OVERRIDES 为空表示沿用 rule_catalog 中手填的默认阈值。",
        "EVALUATION 记录生成时的样本与误判率，便于追溯阈值来源。",
        '"""',
        "",
        f"MIN_CONFIDENCE_OVERRIDES: dict[str, float] = {json.dumps(overrides, ensure_ascii=False, indent=4)}",
        "",
        f"EVALUATION: dict[str, object] = {json.dumps(evaluation, ensure_ascii=False, indent=4)}",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default=str(BACKEND / "eval" / "judge_cases.jsonl"))
    parser.add_argument("--base-url", default="http://localhost:8080/v1")
    parser.add_argument("--api-key", default="")
    parser.add_argument("--model", default="wgh-window-44")
    parser.add_argument("--models", default="")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--temperature", type=float, default=0.7)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--out", default="/tmp/judge_calibration.json")
    parser.add_argument(
        "--thresholds-out",
        default=str(BACKEND / "app" / "judge" / "calibrated_thresholds.py"),
    )
    parser.add_argument("--write-thresholds", action="store_true")
    args = parser.parse_args()

    pack = default_pack()
    rule_index = {
        str(rule["ruleId"]): rule for rule in pack_config(pack)["rules"]
    }
    cases = load_cases(Path(args.cases))
    models = [item.strip() for item in args.models.split(",") if item.strip()]
    client = WghRagClient(
        SimpleNamespace(
            wgh_rag_base_url=args.base_url,
            wgh_rag_api_key=args.api_key,
            wgh_rag_timeout_seconds=args.timeout,
        )
    )

    per_case: list[dict[str, Any]] = []
    neg_conf: dict[str, list[float]] = {}
    pos_conf: dict[str, list[float]] = {}
    for index, case in enumerate(cases):
        window = build_window(pack, case, index)
        results = judge_window(
            client,
            task_id=f"eval_{case.get('id', index)}",
            model=args.model,
            window=window,
            runs=args.runs,
            models=models,
            temperature=args.temperature,
        )
        errors = [item.error for item in results if item.error]
        before_hits, before_rejects = evaluate(results, window, rule_index, strict=False)
        after_hits, after_rejects = evaluate(results, window, rule_index, strict=True)
        expected = set(case.get("expectedRules") or [])
        positive = case.get("label") == "positive"
        if positive:
            for rule_id, value in raw_confidences(results, rule_index).items():
                pos_conf.setdefault(rule_id, []).append(value)
        else:
            for rule_id, value in raw_confidences(results, rule_index).items():
                neg_conf.setdefault(rule_id, []).append(value)
        record = {
            "id": case.get("id"),
            "label": case.get("label"),
            "expectedRules": sorted(expected),
            "before": {"rules": sorted(set(before_hits)), "rejects": sorted(set(before_rejects))},
            "after": {"rules": sorted(set(after_hits)), "rejects": sorted(set(after_rejects))},
            "errors": errors,
        }
        record["before"]["correct"] = (
            expected.issubset(set(before_hits)) if positive else not before_hits
        )
        record["after"]["correct"] = (
            expected.issubset(set(after_hits)) if positive else not after_hits
        )
        per_case.append(record)
        print(json.dumps(record, ensure_ascii=False))

    positives = [item for item in per_case if item["label"] == "positive"]
    negatives = [item for item in per_case if item["label"] == "negative"]
    before = summarize(
        "before",
        len(negatives),
        sum(1 for item in negatives if not item["before"]["correct"]),
        sum(1 for item in negatives if item["before"]["rejects"]),
    )
    after = summarize(
        "after",
        len(negatives),
        sum(1 for item in negatives if not item["after"]["correct"]),
        sum(1 for item in negatives if item["after"]["rejects"]),
    )
    positive_before = sum(1 for item in positives if item["before"]["correct"])
    positive_after = sum(1 for item in positives if item["after"]["correct"])

    overrides: dict[str, float] = {}
    skipped: dict[str, str] = {}
    for rule_id, values in neg_conf.items():
        if not values:
            continue
        rule = rule_index[rule_id]
        current = float((rule.get("thresholds") or {}).get("minConfidence", 0.0))
        candidate = round(min(0.9, max(values) + 0.05), 2)
        if candidate <= current:
            continue
        positives_conf = pos_conf.get(rule_id) or []
        if positives_conf and min(positives_conf) < candidate:
            skipped[rule_id] = (
                f"阈值需 {candidate} 但正例最低置信度 {min(positives_conf)}，保持 {current}"
            )
            continue
        overrides[rule_id] = candidate

    evaluation = {
        "generatedAt": datetime.now(UTC).isoformat(),
        "cases": len(cases),
        "positives": len(positives),
        "negatives": len(negatives),
        "runs": args.runs,
        "models": models or [args.model],
        "before": before,
        "after": after,
        "positiveHit": {"before": positive_before, "after": positive_after},
        "overrides": overrides,
        "skipped": skipped,
    }
    payload = {"evaluation": evaluation, "cases": per_case}
    Path(args.out).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(evaluation, ensure_ascii=False, indent=2))
    if args.write_thresholds:
        write_thresholds(overrides, evaluation, Path(args.thresholds_out))
        print(f"已写入 {args.thresholds_out}")


if __name__ == "__main__":
    main()
