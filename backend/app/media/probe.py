from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.api.errors import AppError
from app.config.settings import Settings


@dataclass(frozen=True)
class VideoMetadata:
    duration_ms: int
    width: int | None
    height: int | None
    fps: float | None
    codec: str | None
    has_audio: bool
    format_name: str
    size_bytes: int


class MediaValidationError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__("UNSUPPORTED_MEDIA", message, status_code=415)


def probe_video(path: Path, settings: Settings) -> VideoMetadata:
    try:
        completed = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(path),
            ],
            capture_output=True,
            timeout=30,
            check=True,
        )
    except FileNotFoundError as exc:
        raise AppError("INTERNAL_ERROR", "ffprobe is not installed") from exc
    except subprocess.CalledProcessError as exc:
        raise MediaValidationError("file is not a decodable video") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaValidationError("ffprobe timed out") from exc

    payload = json.loads(completed.stdout.decode("utf-8", errors="replace") or "{}")
    streams = payload.get("streams") or []
    video_stream = next((item for item in streams if item.get("codec_type") == "video"), None)
    audio_stream = next((item for item in streams if item.get("codec_type") == "audio"), None)
    if video_stream is None:
        raise MediaValidationError("video stream is required")

    format_info = payload.get("format") or {}
    format_name = str(format_info.get("format_name") or "")
    duration = _parse_float(format_info.get("duration")) or _parse_float(video_stream.get("duration"))
    if duration is None or duration <= 0:
        raise MediaValidationError("cannot determine video duration")
    if duration > settings.max_duration_seconds:
        raise MediaValidationError("video duration exceeds limit")

    suffix = path.suffix.lower().lstrip(".")
    if suffix and suffix not in settings.allowed_formats:
        raise MediaValidationError(f"container {suffix} is not allowed")

    fps = _parse_fraction(video_stream.get("avg_frame_rate")) or _parse_fraction(
        video_stream.get("r_frame_rate")
    )
    return VideoMetadata(
        duration_ms=int(duration * 1000),
        width=_parse_int(video_stream.get("width")),
        height=_parse_int(video_stream.get("height")),
        fps=fps,
        codec=video_stream.get("codec_name"),
        has_audio=audio_stream is not None,
        format_name=format_name,
        size_bytes=path.stat().st_size,
    )


def _parse_float(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _parse_int(value: object) -> int | None:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _parse_fraction(value: object) -> float | None:
    if not value or not isinstance(value, str) or "/" not in value:
        return _parse_float(value)
    numerator, denominator = value.split("/", 1)
    try:
        den = float(denominator)
        return float(numerator) / den if den else None
    except ValueError:
        return None
