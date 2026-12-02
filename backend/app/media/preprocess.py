from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.config.settings import Settings
from app.integration.object_store import ObjectStore
from app.storage.ids import new_id


class MediaProcessingError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class WindowSpec:
    segment_id: str
    start_ms: int
    end_ms: int
    keyframe_key: str | None


@dataclass
class PreprocessResult:
    audio_key: str
    windows: list[WindowSpec]


def _run_ffmpeg(args: list[str], timeout: int) -> None:
    try:
        subprocess.run(
            ["ffmpeg", "-nostdin", "-y", "-hide_banner", "-loglevel", "error", *args],
            capture_output=True,
            timeout=timeout,
            check=True,
        )
    except FileNotFoundError as exc:
        raise MediaProcessingError("MEDIA_PROCESSING_FAILED", "ffmpeg binary is missing") from exc
    except subprocess.SubprocessError as exc:
        detail = ""
        stderr = getattr(exc, "stderr", None)
        if stderr:
            detail = stderr.decode("utf-8", errors="replace")[:300]
        raise MediaProcessingError(
            "MEDIA_PROCESSING_FAILED", f"ffmpeg failed: {detail or exc}"
        ) from exc


def preprocess_video(
    *,
    video_path: Path,
    task_id: str,
    duration_ms: int,
    has_audio: bool,
    work_dir: Path,
    store: ObjectStore,
    settings: Settings,
) -> PreprocessResult:
    if not has_audio:
        raise MediaProcessingError("NO_AUDIO_STREAM", "source video has no audio stream")

    audio_path = work_dir / "audio.wav"
    _run_ffmpeg(
        [
            "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000",
            "-c:a", "pcm_s16le", str(audio_path),
        ],
        timeout=settings.ffmpeg_timeout_seconds,
    )
    audio_key = f"tasks/{task_id}/audio.wav"
    store.put_file(audio_key, audio_path, "audio/wav")

    frames_dir = work_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    interval_seconds = 10
    _run_ffmpeg(
        [
            "-i", str(video_path), "-vf", f"fps=1/{interval_seconds}",
            "-q:v", "3", str(frames_dir / "f_%05d.jpg"),
        ],
        timeout=settings.ffmpeg_timeout_seconds,
    )

    windows: list[WindowSpec] = []
    total_ms = max(duration_ms, 1000)
    window_ms = interval_seconds * 1000
    index = 0
    start = 0
    while start < total_ms:
        end = min(start + window_ms, total_ms)
        if end - start >= 1000:
            index += 1
            segment_id = new_id("seg")
            frame_file = frames_dir / f"f_{index:05d}.jpg"
            key: str | None = None
            if frame_file.exists():
                key = f"tasks/{task_id}/frames/{segment_id}_{start}.jpg"
                store.put_file(key, frame_file, "image/jpeg")
            windows.append(
                WindowSpec(segment_id=segment_id, start_ms=start, end_ms=end, keyframe_key=key)
            )
        start = end
    if not windows:
        raise MediaProcessingError("MEDIA_PROCESSING_FAILED", "no analysis windows were produced")
    return PreprocessResult(audio_key=audio_key, windows=windows)
