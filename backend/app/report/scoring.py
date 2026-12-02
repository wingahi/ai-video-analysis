from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.config.constants import DEFAULT_DIMENSION_WEIGHTS, GRADE_THRESHOLDS
from app.report.calibration import CalibrationConfig


def grade_for(score: float | None, thresholds: dict[str, float] | None = None) -> str | None:
    if score is None:
        return None
    limits = thresholds or GRADE_THRESHOLDS
    if score >= limits.get("A", GRADE_THRESHOLDS["A"]):
        return "A"
    if score >= limits.get("B", GRADE_THRESHOLDS["B"]):
        return "B"
    if score >= limits.get("C", GRADE_THRESHOLDS["C"]):
        return "C"
    return "D"


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def sharpness_score(variance: float) -> float:
    return _clamp((variance - 20.0) / 80.0 * 100.0)


def exposure_score(over_ratio: float, under_ratio: float) -> float:
    return _clamp(100.0 * (1.0 - 2.0 * (over_ratio + under_ratio)))


def contrast_score(contrast: float) -> float:
    return _clamp(contrast / 0.25 * 100.0)


def loudness_score(dbfs: float) -> float:
    return _clamp(100.0 - abs(dbfs + 20.0) * 4.0)


def clipping_score(ratio: float) -> float:
    return _clamp(100.0 * (1.0 - min(1.0, ratio / 0.01)))


def silence_score(ratio: float) -> float:
    return _clamp(100.0 - max(0.0, ratio - 0.2) * 200.0)


def resolution_score(width: int | None, height: int | None) -> float | None:
    if not width or not height:
        return None
    short_side = min(width, height)
    return _clamp(short_side / 1080.0 * 100.0)


def fps_score(fps: float | None) -> float | None:
    if fps is None:
        return None
    return _clamp(fps / 30.0 * 100.0)


@dataclass
class DimensionResult:
    dimension: str
    score: float | None
    confidence: float
    indicators: dict[str, Any] = field(default_factory=dict)


@dataclass
class QualityResult:
    overall: float | None
    grade: str | None
    dimensions: dict[str, DimensionResult] = field(default_factory=dict)
    confidence: float = 0.0
    coverage: float = 0.0
    top_deductions: list[dict[str, Any]] = field(default_factory=list)
    scoring_mode: str = "RULE"
    calibration_id: str | None = None

    def to_report(self) -> dict[str, Any]:
        return {
            "score": round(self.overall, 1) if self.overall is not None else None,
            "grade": self.grade,
            "dimensions": {
                name: round(result.score, 1)
                for name, result in self.dimensions.items()
                if result.score is not None
            },
            "confidence": round(self.confidence, 3),
            "topDeductions": self.top_deductions,
            "scoringMode": self.scoring_mode,
            "calibrationId": self.calibration_id,
        }


def _visual_dimension(segments: list[dict[str, Any]]) -> DimensionResult | None:
    sharp_values = [float(item["blurVariance"]) for item in segments if item.get("blurVariance") is not None]
    exposure_values = [
        (float(item.get("overexposureRatio") or 0.0), float(item.get("underexposureRatio") or 0.0))
        for item in segments
        if item.get("overexposureRatio") is not None
    ]
    contrast_values = [float(item["contrast"]) for item in segments if item.get("contrast") is not None]
    if not sharp_values and not exposure_values and not contrast_values:
        return None
    indicators: dict[str, float] = {}
    weights: dict[str, float] = {}
    if sharp_values:
        indicators["sharpness"] = sharpness_score(_mean(sharp_values) or 0.0)
        weights["sharpness"] = 40.0
    if exposure_values:
        indicators["exposure"] = exposure_score(
            _mean([item[0] for item in exposure_values]) or 0.0,
            _mean([item[1] for item in exposure_values]) or 0.0,
        )
        weights["exposure"] = 35.0
    if contrast_values:
        indicators["contrast"] = contrast_score(_mean(contrast_values) or 0.0)
        weights["contrast"] = 25.0
    score = sum(indicators[name] * weights[name] for name in indicators) / sum(weights.values())
    return DimensionResult("visual", round(score, 2), 0.85, indicators)


def _audio_dimension(segments: list[dict[str, Any]]) -> DimensionResult | None:
    audios = [item["audio"] for item in segments if item.get("audio")]
    if not audios:
        return None
    indicators = {
        "loudness": loudness_score(_mean([float(item["loudnessDbfs"]) for item in audios]) or -60.0),
        "clipping": clipping_score(_mean([float(item["clippingRatio"]) for item in audios]) or 0.0),
        "silence": silence_score(_mean([float(item["silenceRatio"]) for item in audios]) or 0.0),
    }
    weights = {"loudness": 50.0, "clipping": 30.0, "silence": 20.0}
    score = sum(indicators[name] * weights[name] for name in indicators) / sum(weights.values())
    return DimensionResult("audio", round(score, 2), 0.85, indicators)


def _performance_dimension(segments: list[dict[str, Any]]) -> DimensionResult | None:
    persons = [item.get("persons") or [] for item in segments]
    if not persons:
        return None
    presence = sum(1.0 for item in persons if item) / len(persons)
    raised = sum(
        1.0
        for item in persons
        for person in item
        if (person.get("gesture") or {}).get("handsRaised", 0) > 0
    )
    total_persons = sum(len(item) for item in persons)
    activity = raised / total_persons if total_persons else 0.0

    expressive_labels = {"OPEN_PALM", "VICTORY", "POINTING", "THUMBS_UP", "OK", "WAVE"}
    detected = [
        gesture
        for item in segments
        for gesture in (item.get("gestures") or [])
        if gesture.get("label")
    ]
    if detected:
        expressive = sum(1.0 for gesture in detected if gesture["label"] in expressive_labels)
        fine_activity = expressive / len(detected)
        score = 50.0 * presence + 25.0 * activity + 25.0 * fine_activity
        indicators = {
            "personPresence": round(presence, 4),
            "gestureActivity": round(activity, 4),
            "fineGrainedGestureActivity": round(fine_activity, 4),
            "gestureSamples": len(detected),
        }
    else:
        score = 60.0 * presence + 40.0 * activity
        indicators = {"personPresence": round(presence, 4), "gestureActivity": round(activity, 4)}
    return DimensionResult("performance", round(score, 2), 0.7, indicators)


def _expression_dimension(segments: list[dict[str, Any]]) -> DimensionResult | None:
    faces = [
        person
        for item in segments
        for person in (item.get("persons") or [])
        if person.get("faceVisible")
    ]
    if not faces:
        return None
    gaze_values = [
        person
        for person in faces
        if (person.get("gaze") or {}).get("onCamera") is not None
    ]
    gaze_ratio = (
        sum(1.0 for person in gaze_values if person["gaze"]["onCamera"]) / len(gaze_values)
        if gaze_values
        else 0.5
    )
    mouth_values = [
        float(person["expression"]["mouthOpen"])
        for person in faces
        if (person.get("expression") or {}).get("mouthOpen") is not None
    ]
    mouth_variation = (max(mouth_values) - min(mouth_values)) if len(mouth_values) > 1 else 0.0
    activity = min(1.0, mouth_variation / 0.08)
    score = 50.0 * gaze_ratio + 30.0 + 20.0 * activity
    indicators = {
        "gazeOnCamera": round(gaze_ratio, 4),
        "mouthVariation": round(mouth_variation, 4),
        "faceSamples": len(faces),
    }
    return DimensionResult("expression", round(score, 2), 0.65, indicators)


def _production_dimension(
    segments: list[dict[str, Any]], video: dict[str, Any] | None
) -> DimensionResult | None:
    indicators: dict[str, float] = {}
    weights: dict[str, float] = {}
    if video:
        resolution = resolution_score(video.get("width"), video.get("height"))
        if resolution is not None:
            indicators["resolution"] = resolution
            weights["resolution"] = 50.0
        fps_value = fps_score(video.get("fps"))
        if fps_value is not None:
            indicators["fps"] = fps_value
            weights["fps"] = 30.0
    skin_values = [float(item["skinRatio"]) for item in segments if item.get("skinRatio") is not None]
    if skin_values:
        indicators["composition"] = _clamp(100.0 - abs((_mean(skin_values) or 0.0) - 0.08) * 500.0)
        weights["composition"] = 20.0
    if not indicators:
        return None
    score = sum(indicators[name] * weights[name] for name in indicators) / sum(weights.values())
    return DimensionResult("production", round(score, 2), 0.8, indicators)


def score_from_segments(
    segments: list[dict[str, Any]],
    video: dict[str, Any] | None = None,
    calibration: CalibrationConfig | None = None,
    calibration_id: str | None = None,
) -> QualityResult:
    """按可用维度计算视频级质量分；缺失维度的权重在剩余维度内重新归一化。

    若存在已启用的校准配置且所有维度齐全，则使用人工标注拟合的权重、截距与阈值。
    """
    dimensions: dict[str, DimensionResult] = {}
    for builder in (
        _visual_dimension(segments),
        _audio_dimension(segments),
        _performance_dimension(segments),
        _expression_dimension(segments),
        _production_dimension(segments, video),
    ):
        if builder is not None and builder.score is not None:
            dimensions[builder.dimension] = builder

    if not dimensions:
        return QualityResult(overall=None, grade=None)

    total_weight = sum(DEFAULT_DIMENSION_WEIGHTS[name] for name in dimensions)
    overall = sum(
        (result.score or 0.0) * DEFAULT_DIMENSION_WEIGHTS[name] for name, result in dimensions.items()
    ) / total_weight
    confidence = sum(
        result.confidence * DEFAULT_DIMENSION_WEIGHTS[name] for name, result in dimensions.items()
    ) / total_weight

    scoring_mode = "RULE"
    thresholds: dict[str, float] | None = None
    applied_calibration_id: str | None = None
    if calibration is not None:
        scores = {name: (result.score or 0.0) for name, result in dimensions.items()}
        if calibration.applies(scores):
            overall = _clamp(
                calibration.intercept
                + sum(calibration.weights[name] * scores[name] for name in calibration.weights)
            )
            thresholds = calibration.thresholds
            scoring_mode = "CALIBRATED"
            applied_calibration_id = calibration_id

    deductions = [
        {
            "dimension": name,
            "indicator": indicator,
            "pointsLost": round(100.0 - value, 1),
            "reason": "指标低于建议值" if value < 70 else "轻微扣分",
        }
        for name, result in dimensions.items()
        for indicator, value in result.indicators.items()
        if isinstance(value, (int, float)) and value < 85
    ]
    deductions.sort(key=lambda item: item["pointsLost"], reverse=True)

    return QualityResult(
        overall=round(overall, 2),
        grade=grade_for(overall, thresholds),
        dimensions=dimensions,
        confidence=round(confidence, 3),
        coverage=round(total_weight, 3),
        top_deductions=deductions[:3],
        scoring_mode=scoring_mode,
        calibration_id=applied_calibration_id,
    )
