from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ViolationLabel:
    category: str
    sub_category: str | None
    severity: str
    start_ms: int
    end_ms: int


def parse_violations(payload: Any) -> list[ViolationLabel]:
    if isinstance(payload, dict):
        items = payload.get("violations") or []
    elif isinstance(payload, list):
        items = payload
    else:
        items = []
    labels: list[ViolationLabel] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        category = str(item.get("category") or "").strip()
        if not category:
            continue
        start = int(item.get("startMs") or 0)
        end = int(item.get("endMs") or start)
        labels.append(
            ViolationLabel(
                category=category,
                sub_category=(str(item["subCategory"]) if item.get("subCategory") else None),
                severity=str(item.get("severity") or "UNKNOWN"),
                start_ms=start,
                end_ms=max(end, start),
            )
        )
    return labels


def temporal_iou(left: ViolationLabel, right: ViolationLabel) -> float:
    overlap = min(left.end_ms, right.end_ms) - max(left.start_ms, right.start_ms)
    if overlap <= 0:
        return 0.0
    union = max(left.end_ms, right.end_ms) - min(left.start_ms, right.start_ms)
    return overlap / union if union > 0 else 0.0


def _compatible(truth: ViolationLabel, predicted: ViolationLabel) -> bool:
    if truth.category != predicted.category:
        return False
    if truth.sub_category and truth.sub_category != predicted.sub_category:
        return False
    return True


def match_sample(
    task_id: str,
    truth: list[ViolationLabel],
    predicted: list[ViolationLabel],
    iou_threshold: float,
) -> dict[str, Any]:
    used: set[int] = set()
    matched: list[dict[str, Any]] = []
    missed: list[dict[str, Any]] = []

    for item in truth:
        best_index: int | None = None
        best_iou = 0.0
        for index, candidate in enumerate(predicted):
            if index in used or not _compatible(item, candidate):
                continue
            iou = temporal_iou(item, candidate)
            if iou > best_iou:
                best_iou = iou
                best_index = index
        if best_index is not None and best_iou >= iou_threshold:
            used.add(best_index)
            candidate = predicted[best_index]
            matched.append(
                {
                    "taskId": task_id,
                    "category": item.category,
                    "subCategory": item.sub_category,
                    "iou": round(best_iou, 4),
                    "truthSeverity": item.severity,
                    "predictedSeverity": candidate.severity,
                }
            )
        else:
            missed.append(
                {
                    "taskId": task_id,
                    "category": item.category,
                    "subCategory": item.sub_category,
                    "startMs": item.start_ms,
                    "endMs": item.end_ms,
                    "severity": item.severity,
                }
            )

    extra = [
        {
            "taskId": task_id,
            "category": candidate.category,
            "subCategory": candidate.sub_category,
            "startMs": candidate.start_ms,
            "endMs": candidate.end_ms,
            "severity": candidate.severity,
        }
        for index, candidate in enumerate(predicted)
        if index not in used
    ]

    return {
        "taskId": task_id,
        "truthCount": len(truth),
        "predictedCount": len(predicted),
        "tp": len(matched),
        "fp": len(extra),
        "fn": len(missed),
        "matched": matched,
        "missing": missed,
        "extra": extra,
    }


def _safe_div(numerator: float, denominator: float) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def aggregate(results: list[dict[str, Any]]) -> dict[str, Any]:
    tp = sum(item["tp"] for item in results)
    fp = sum(item["fp"] for item in results)
    fn = sum(item["fn"] for item in results)
    truth_total = tp + fn
    predicted_total = tp + fp
    precision = _safe_div(tp, predicted_total)
    recall = _safe_div(tp, truth_total)
    f1 = _safe_div(2 * precision * recall, precision + recall) if precision + recall else 0.0

    severity_correct = sum(
        1
        for result in results
        for pair in result["matched"]
        if pair["truthSeverity"] == pair["predictedSeverity"]
    )
    severity_accuracy = _safe_div(severity_correct, tp)

    per_category: dict[str, dict[str, Any]] = {}
    for result in results:
        for key in ("matched", "missing", "extra"):
            for item in result[key]:
                category = item["category"]
                bucket = per_category.setdefault(
                    category, {"tp": 0, "fp": 0, "fn": 0}
                )
                bucket["tp" if key == "matched" else "fp" if key == "extra" else "fn"] += 1
    for category, bucket in per_category.items():
        cat_precision = _safe_div(bucket["tp"], bucket["tp"] + bucket["fp"])
        cat_recall = _safe_div(bucket["tp"], bucket["tp"] + bucket["fn"])
        bucket["precision"] = cat_precision
        bucket["recall"] = cat_recall
        bucket["f1"] = (
            _safe_div(2 * cat_precision * cat_recall, cat_precision + cat_recall)
            if cat_precision + cat_recall
            else 0.0
        )
        for name in ("tp", "fp", "fn"):
            bucket[name] = int(bucket[name])

    return {
        "sampleCount": len(results),
        "truthCount": truth_total,
        "predictedCount": predicted_total,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "severityAccuracy": severity_accuracy,
        "perCategory": per_category,
    }
