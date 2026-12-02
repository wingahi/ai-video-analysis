from __future__ import annotations

from pathlib import Path
from typing import Any


class VisionUnavailable(RuntimeError):
    pass


def _cv2():
    try:
        import cv2  # type: ignore
    except ImportError as exc:
        raise VisionUnavailable("opencv is not installed") from exc
    return cv2


def frame_metrics(path: Path) -> dict[str, Any]:
    cv2 = _cv2()
    import numpy as np
    image = cv2.imread(str(path))
    if image is None:
        raise VisionUnavailable(f"cannot read frame {path}")
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    blur_variance = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    brightness = float(np.mean(gray) / 255.0)
    over = float(np.mean(gray >= 245))
    under = float(np.mean(gray <= 10))
    contrast = float(np.std(gray) / 255.0)

    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    lower = np.array([0, 30, 60], dtype=np.uint8)
    upper = np.array([25, 180, 255], dtype=np.uint8)
    skin = cv2.inRange(hsv, lower, upper)
    skin_ratio = float(np.count_nonzero(skin) / skin.size)

    return {
        "blurVariance": round(blur_variance, 2),
        "brightness": round(brightness, 4),
        "contrast": round(contrast, 4),
        "overexposureRatio": round(over, 4),
        "underexposureRatio": round(under, 4),
        "skinRatio": round(skin_ratio, 4),
    }


def visual_flags(metrics: dict[str, Any]) -> list[dict[str, Any]]:
    flags: list[dict[str, Any]] = []
    skin_ratio = float(metrics.get("skinRatio") or 0.0)
    if skin_ratio >= 0.35:
        flags.append({"type": "SKIN_EXPOSURE", "score": round(min(skin_ratio, 1.0), 3)})
    return flags
