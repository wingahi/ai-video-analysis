from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config.settings import Settings


class GestureUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class HandGesture:
    hand: str
    gesture: str
    confidence: float
    bbox: tuple[float, float, float, float]

    def as_dict(self) -> dict[str, Any]:
        return {
            "hand": self.hand,
            "label": self.gesture,
            "confidence": round(self.confidence, 3),
            "bbox": [round(value, 4) for value in self.bbox],
        }


# 21 个手部关键点：腕=0，指尖/近端指节用于判断伸展
_TIPS = {"thumb": 4, "index": 8, "middle": 12, "ring": 16, "pinky": 20}
_PIPS = {"thumb": 3, "index": 6, "middle": 10, "ring": 14, "pinky": 18}


def _modules():
    try:
        import cv2  # type: ignore
        import mediapipe as mp  # type: ignore
        import numpy as np  # type: ignore
    except ImportError as exc:
        raise GestureUnavailable(f"mediapipe runtime is unavailable: {exc}") from exc
    return cv2, mp, np


def _dist(a: Any, b: Any) -> float:
    return float(((a.x - b.x) ** 2 + (a.y - b.y) ** 2) ** 0.5)


def _extended(landmarks: Any, name: str, wrist: Any) -> bool:
    tip = landmarks[_TIPS[name]]
    pip = landmarks[_PIPS[name]]
    if name == "thumb":
        return _dist(tip, wrist) > _dist(pip, wrist) * 1.05
    return _dist(tip, wrist) > _dist(pip, wrist) * 1.12


def classify_hand(landmarks: Any, hand_label: str, score: float) -> HandGesture:
    wrist = landmarks[0]
    extended = {
        name: _extended(landmarks, name, wrist) for name in ("thumb", "index", "middle", "ring", "pinky")
    }
    thumb_tip = landmarks[4]
    index_tip = landmarks[8]
    palm_width = max(_dist(landmarks[5], landmarks[17]), 1e-6)
    pinch_ratio = _dist(thumb_tip, index_tip) / palm_width

    if extended["index"] and extended["middle"] and not extended["ring"] and not extended["pinky"]:
        label = "VICTORY"
    elif extended["index"] and not extended["middle"] and not extended["ring"] and not extended["pinky"]:
        label = "POINTING"
    elif all(extended.values()):
        label = "OPEN_PALM"
    elif not any(extended.values()):
        label = "FIST"
    elif extended["thumb"] and not extended["index"] and not extended["middle"]:
        label = "THUMBS_UP" if thumb_tip.y < wrist.y else "THUMBS_DOWN"
    elif extended["thumb"] and extended["pinky"] and not extended["index"]:
        label = "CALL_ME"
    else:
        label = "UNKNOWN"

    # OK / 捏合：拇指与食指接近，其余三指伸展
    if pinch_ratio < 0.35 and extended["middle"] and extended["ring"] and extended["pinky"]:
        label = "OK" if pinch_ratio < 0.22 else "PINCH"

    xs = [item.x for item in landmarks]
    ys = [item.y for item in landmarks]
    bbox = (
        max(0.0, min(xs)),
        max(0.0, min(ys)),
        min(1.0, max(xs)),
        min(1.0, max(ys)),
    )
    confidence = round(min(1.0, max(0.0, score)), 3)
    return HandGesture(hand=hand_label, gesture=label, confidence=confidence, bbox=bbox)


def detect_gestures(path: Path, settings: Settings) -> list[HandGesture]:
    """用 MediaPipe Hands 提取手部关键点并做细粒度手势分类（每帧最多两只手）。"""
    cv2, mp, np = _modules()  # noqa: F841
    image = cv2.imread(str(path))
    if image is None:
        raise GestureUnavailable(f"cannot read keyframe {path}")
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)

    hands = mp.solutions.hands.Hands(
        static_image_mode=True,
        max_num_hands=2,
        model_complexity=int(settings.gesture_model_complexity),
        min_detection_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    try:
        result = hands.process(rgb)
        if not result.multi_hand_landmarks:
            return []
        gestures: list[HandGesture] = []
        for index, hand_landmarks in enumerate(result.multi_hand_landmarks):
            label = "Hand"
            score = 0.5
            if result.multi_handedness and index < len(result.multi_handedness):
                classification = result.multi_handedness[index].classification[0]
                label = str(classification.label)
                score = float(classification.score)
            gestures.append(classify_hand(hand_landmarks.landmark, label, score))
        return gestures
    finally:
        hands.close()


def warmup(settings: Settings) -> str:
    """实例化 Hands 并跑一次空白帧，确保模型资源可用。"""
    _cv2, mp, np = _modules()
    hands = mp.solutions.hands.Hands(
        static_image_mode=True,
        max_num_hands=2,
        model_complexity=int(settings.gesture_model_complexity),
        min_detection_confidence=0.5,
    )
    try:
        hands.process(np.zeros((64, 64, 3), dtype=np.uint8))
    finally:
        hands.close()
    return "mediapipe-hands"
