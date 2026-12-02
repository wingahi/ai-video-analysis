from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from app.config.constants import DEFAULT_DIMENSION_WEIGHTS, DIMENSIONS, GRADE_THRESHOLDS


@dataclass(frozen=True)
class CalibrationConfig:
    weights: dict[str, float]
    thresholds: dict[str, float]
    intercept: float = 0.0
    method: str = "ridge-nnls+quantile"

    def applies(self, available: Iterable[str]) -> bool:
        names = set(available)
        return bool(self.weights) and all(name in names for name in self.weights)


@dataclass(frozen=True)
class SampleVector:
    task_id: str
    human_score: float
    human_grade: str | None
    dimensions: dict[str, float]


class CalibrationError(RuntimeError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.details = details or {}


def config_to_json(config: CalibrationConfig) -> dict[str, Any]:
    return {
        "weights": dict(config.weights),
        "thresholds": dict(config.thresholds),
        "intercept": config.intercept,
        "method": config.method,
    }


def config_from_json(payload: dict[str, Any] | None) -> CalibrationConfig | None:
    if not payload:
        return None
    weights = {name: float(value) for name, value in (payload.get("weights") or {}).items()}
    thresholds = {
        name: float(value) for name, value in (payload.get("thresholds") or {}).items()
    }
    if not weights or not thresholds:
        return None
    return CalibrationConfig(
        weights=weights,
        thresholds=thresholds,
        intercept=float(payload.get("intercept") or 0.0),
        method=str(payload.get("method") or "ridge-nnls+quantile"),
    )


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _ranks(values: Any) -> Any:
    import numpy as np

    array = np.asarray(values, dtype=float)
    order = np.argsort(array, kind="mergesort")
    ranks = np.empty(len(array), dtype=float)
    ranks[order] = np.arange(1, len(array) + 1, dtype=float)
    sorted_values = array[order]
    index = 0
    while index < len(array):
        end = index
        while end + 1 < len(array) and sorted_values[end + 1] == sorted_values[index]:
            end += 1
        if end > index:
            ranks[order[index : end + 1]] = (index + end + 2) / 2.0
        index = end + 1
    return ranks


def _spearman(predicted: Any, truth: Any) -> float:
    import numpy as np

    if len(predicted) < 3:
        return 0.0
    r1 = _ranks(predicted)
    r2 = _ranks(truth)
    if float(np.std(r1)) == 0.0 or float(np.std(r2)) == 0.0:
        return 0.0
    value = float(np.corrcoef(r1, r2)[0, 1])
    return round(0.0 if np.isnan(value) else value, 4)


def _mae(predicted: Any, truth: Any) -> float:
    import numpy as np

    return round(float(np.mean(np.abs(np.asarray(predicted) - np.asarray(truth)))), 4)


def _grade(score: float, thresholds: dict[str, float]) -> str:
    if score >= thresholds.get("A", GRADE_THRESHOLDS["A"]):
        return "A"
    if score >= thresholds.get("B", GRADE_THRESHOLDS["B"]):
        return "B"
    if score >= thresholds.get("C", GRADE_THRESHOLDS["C"]):
        return "C"
    return "D"


def _thresholds_from_grades(predicted: Any, grades: list[str]) -> dict[str, float] | None:
    import numpy as np

    total = len(grades)
    if total == 0:
        return None
    proportion = {name: grades.count(name) / total for name in ("A", "B", "C", "D")}
    array = np.asarray(predicted, dtype=float)
    a = 101.0 if proportion["A"] == 0 else float(np.quantile(array, 1 - proportion["A"]))
    b = 101.0 if proportion["A"] + proportion["B"] >= 1 else float(
        np.quantile(array, 1 - proportion["A"] - proportion["B"])
    )
    c = 101.0 if proportion["A"] + proportion["B"] + proportion["C"] >= 1 else float(
        np.quantile(array, 1 - proportion["A"] - proportion["B"] - proportion["C"])
    )
    a = _clamp(a)
    b = min(_clamp(b), a - 1.0)
    c = min(_clamp(c), b - 1.0)
    if c < 0:
        return None
    return {"A": round(a, 2), "B": round(b, 2), "C": round(c, 2)}


def fit_calibration(
    samples: list[SampleVector], min_samples: int
) -> tuple[CalibrationConfig, dict[str, Any]]:
    """用真实人工标注样本拟合维度权重与等级阈值；样本不足或维度缺失时显式失败。"""
    import numpy as np

    complete = [
        sample
        for sample in samples
        if all(name in sample.dimensions for name in DIMENSIONS)
    ]
    if len(complete) < min_samples:
        raise CalibrationError(
            "insufficient calibration samples",
            {
                "required": min_samples,
                "received": len(samples),
                "complete": len(complete),
                "missingDimensions": [
                    name
                    for name in DIMENSIONS
                    if any(name not in sample.dimensions for sample in samples)
                ],
            },
        )

    features = np.array(
        [[sample.dimensions[name] for name in DIMENSIONS] for sample in complete], dtype=float
    )
    truth = np.array([sample.human_score for sample in complete], dtype=float)

    design = np.column_stack([np.ones(len(complete)), features])
    ridge = 1e-3 * np.eye(design.shape[1])
    ridge[0, 0] = 0.0
    coefficients = np.linalg.solve(design.T @ design + ridge, design.T @ truth)
    raw_weights = np.maximum(coefficients[1:], 0.0)
    if float(raw_weights.sum()) <= 0:
        raw_weights = np.array([DEFAULT_DIMENSION_WEIGHTS[name] for name in DIMENSIONS])
    weights = raw_weights / raw_weights.sum()
    intercept = float(np.mean(truth - features @ weights))
    predicted = np.clip(intercept + features @ weights, 0.0, 100.0)

    baseline_weights = np.array([DEFAULT_DIMENSION_WEIGHTS[name] for name in DIMENSIONS])
    baseline = features @ baseline_weights / baseline_weights.sum()
    baseline = np.clip(baseline, 0.0, 100.0)

    grades = [sample.human_grade for sample in complete if sample.human_grade]
    thresholds = _thresholds_from_grades(predicted, grades) if grades else None
    method = "ridge-nnls+quantile"
    if thresholds is None:
        thresholds = dict(GRADE_THRESHOLDS)
        method = "ridge-nnls+default-thresholds"

    grade_agreement = None
    if grades:
        predicted_grades = [_grade(float(value), thresholds) for value in predicted]
        grade_agreement = round(
            sum(1 for left, right in zip(predicted_grades, grades) if left == right) / len(grades),
            4,
        )

    config = CalibrationConfig(
        weights={name: round(float(weight), 6) for name, weight in zip(DIMENSIONS, weights)},
        thresholds=thresholds,
        intercept=round(intercept, 6),
        method=method,
    )
    metrics = {
        "sampleCount": len(complete),
        "skippedIncomplete": len(samples) - len(complete),
        "baselineMae": _mae(baseline, truth),
        "calibratedMae": _mae(predicted, truth),
        "maeImprovement": round(_mae(baseline, truth) - _mae(predicted, truth), 4),
        "spearman": _spearman(predicted, truth),
        "gradeAgreement": grade_agreement,
        "humanGradeCount": len(grades),
    }
    return config, metrics
