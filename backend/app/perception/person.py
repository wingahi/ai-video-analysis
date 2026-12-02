from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.config.settings import Settings


class PersonAnalysisUnavailable(RuntimeError):
    pass


@dataclass
class PersonDetection:
    bbox: tuple[float, float, float, float]  # x1, y1, x2, y2（归一化）
    confidence: float
    face_box: tuple[float, float, float, float] | None
    expression: dict[str, Any] = field(default_factory=dict)
    gesture: dict[str, Any] = field(default_factory=dict)
    gaze: dict[str, Any] = field(default_factory=dict)
    posture: dict[str, Any] = field(default_factory=dict)


@dataclass
class TrackSummary:
    person_key: str
    first_ms: int
    last_ms: int
    screen_time_ms: int
    face_visible_ms: int
    confidence: float


def _modules():
    try:
        import cv2  # type: ignore
        import mediapipe as mp  # type: ignore
        import numpy as np  # type: ignore
    except ImportError as exc:
        raise PersonAnalysisUnavailable(f"mediapipe runtime is unavailable: {exc}") from exc
    return cv2, mp, np


def _dist(a: Any, b: Any) -> float:
    ax = getattr(a, "x", None)
    ay = getattr(a, "y", None)
    if ax is None or ay is None:
        ax, ay = a[0], a[1]
    bx = getattr(b, "x", None)
    by = getattr(b, "y", None)
    if bx is None or by is None:
        bx, by = b[0], b[1]
    return float(((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5)


def analyze_keyframe(path: Path, settings: Settings) -> list[PersonDetection]:
    """用 MediaPipe Pose + FaceMesh 提取人体框、人脸框与表情/手势/视线基础指标。"""
    cv2, mp, np = _modules()  # noqa: F841
    image = cv2.imread(str(path))
    if image is None:
        raise PersonAnalysisUnavailable(f"cannot read keyframe {path}")
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)

    pose = mp.solutions.pose.Pose(
        static_image_mode=True,
        model_complexity=2,
        enable_segmentation=False,
        min_detection_confidence=0.5,
    )
    face_mesh = mp.solutions.face_mesh.FaceMesh(
        static_image_mode=True,
        max_num_faces=2,
        refine_landmarks=True,
        min_detection_confidence=0.5,
    )
    try:
        pose_result = pose.process(rgb)
        if pose_result.pose_landmarks is None:
            return []
        landmarks = pose_result.pose_landmarks.landmark
        xs = [item.x for item in landmarks if item.visibility >= 0.3]
        ys = [item.y for item in landmarks if item.visibility >= 0.3]
        if not xs or not ys:
            return []
        bbox = (max(0.0, min(xs)), max(0.0, min(ys)), min(1.0, max(xs)), min(1.0, max(ys)))
        confidence = round(
            sum(item.visibility for item in landmarks) / len(landmarks), 3
        )

        shoulder_y = (landmarks[11].y + landmarks[12].y) / 2.0
        shoulder_mid_x = (landmarks[11].x + landmarks[12].x) / 2.0
        left_raised = landmarks[15].y < shoulder_y
        right_raised = landmarks[16].y < shoulder_y
        arms_open = (
            abs(landmarks[15].x - landmarks[11].x) > 0.18
            and abs(landmarks[16].x - landmarks[12].x) > 0.18
        )
        if left_raised and right_raised:
            gesture_label = "BOTH_HANDS_RAISED"
        elif left_raised or right_raised:
            gesture_label = "HAND_RAISED"
        elif arms_open:
            gesture_label = "ARMS_OPEN"
        else:
            gesture_label = "NEUTRAL"
        gesture = {
            "label": gesture_label,
            "handsRaised": int(left_raised) + int(right_raised),
            "armsOpen": arms_open,
        }

        shoulder_tilt = abs(landmarks[11].y - landmarks[12].y)
        head_offset = landmarks[0].x - shoulder_mid_x
        posture = {
            "shoulderTilt": round(shoulder_tilt, 4),
            "headOffset": round(head_offset, 4),
        }

        face_box = None
        expression: dict[str, Any] = {"label": "unknown"}
        gaze: dict[str, Any] = {"onCamera": None}
        face_result = face_mesh.process(rgb)
        if face_result.multi_face_landmarks:
            mesh = face_result.multi_face_landmarks[0].landmark
            fx = [item.x for item in mesh]
            fy = [item.y for item in mesh]
            face_box = (max(0.0, min(fx)), max(0.0, min(fy)), min(1.0, max(fx)), min(1.0, max(fy)))
            face_height = max(_dist(mesh[10], mesh[152]), 1e-6)
            mouth_open = _dist(mesh[13], mesh[14]) / face_height
            mouth_width = max(_dist(mesh[61], mesh[291]), 1e-6)
            smile = _dist(mesh[61], mesh[291]) / max(_dist(mesh[0], mesh[152]), 1e-6)
            brow_raise = (_dist(mesh[105], mesh[159]) + _dist(mesh[334], mesh[386])) / (2 * face_height)
            eye_width_left = max(_dist(mesh[33], mesh[133]), 1e-6)
            iris_left = mesh[468] if len(mesh) > 468 else mesh[159]
            gaze_x = _dist(mesh[33], iris_left) / eye_width_left
            expression = {
                "label": "unknown",
                "mouthOpen": round(mouth_open, 4),
                "mouthWidth": round(mouth_width, 4),
                "smileRatio": round(smile, 4),
                "browRaise": round(brow_raise, 4),
                "confidence": round(confidence, 3),
            }
            gaze = {
                "onCamera": abs(gaze_x - 0.5) <= 0.15,
                "horizontalRatio": round(gaze_x, 4),
            }

        return [
            PersonDetection(
                bbox=bbox,
                confidence=confidence,
                face_box=face_box,
                expression=expression,
                gesture=gesture,
                gaze=gaze,
                posture=posture,
            )
        ]
    finally:
        pose.close()
        face_mesh.close()


def _iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    if x2 <= x1 or y2 <= y1:
        return 0.0
    inter = (x2 - x1) * (y2 - y1)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


class Tracker:
    """基于 IoU 的轻量轨迹关联；只输出匿名 person_key，不做身份识别。"""

    def __init__(self, iou_threshold: float = 0.3) -> None:
        self.iou_threshold = iou_threshold
        self._tracks: dict[str, dict[str, Any]] = {}
        self._counter = 0

    def assign(
        self, detections: list[PersonDetection], start_ms: int, end_ms: int
    ) -> list[tuple[str, PersonDetection]]:
        unmatched = list(detections)
        assigned: list[tuple[str, PersonDetection]] = []
        for key, track in list(self._tracks.items()):
            best_index = -1
            best_iou = self.iou_threshold
            for index, detection in enumerate(unmatched):
                score = _iou(track["bbox"], detection.bbox)
                if score > best_iou:
                    best_iou = score
                    best_index = index
            if best_index >= 0:
                detection = unmatched.pop(best_index)
                track["bbox"] = detection.bbox
                track["last_ms"] = end_ms
                track["screen_time_ms"] += end_ms - start_ms
                if detection.face_box is not None:
                    track["face_visible_ms"] += end_ms - start_ms
                track["confidences"].append(detection.confidence)
                assigned.append((key, detection))
        for detection in unmatched:
            self._counter += 1
            key = f"p_{self._counter}"
            self._tracks[key] = {
                "bbox": detection.bbox,
                "first_ms": start_ms,
                "last_ms": end_ms,
                "screen_time_ms": end_ms - start_ms,
                "face_visible_ms": (end_ms - start_ms) if detection.face_box is not None else 0,
                "confidences": [detection.confidence],
            }
            assigned.append((key, detection))
        return assigned

    def summary(self) -> list[TrackSummary]:
        results: list[TrackSummary] = []
        for key, track in self._tracks.items():
            confidences = track["confidences"] or [0.0]
            results.append(
                TrackSummary(
                    person_key=key,
                    first_ms=track["first_ms"],
                    last_ms=track["last_ms"],
                    screen_time_ms=track["screen_time_ms"],
                    face_visible_ms=track["face_visible_ms"],
                    confidence=round(sum(confidences) / len(confidences), 3),
                )
            )
        return results
