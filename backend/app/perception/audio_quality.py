from __future__ import annotations

import math
import wave
from pathlib import Path


class AudioQualityUnavailable(RuntimeError):
    pass


def _read_mono(path: Path) -> tuple[list[float], int]:
    import numpy as np  # type: ignore

    try:
        with wave.open(str(path), "rb") as handle:
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            rate = handle.getframerate()
            frames = handle.readframes(handle.getnframes())
    except (wave.Error, OSError) as exc:
        raise AudioQualityUnavailable(f"cannot read wav: {exc}") from exc
    if width != 2:
        raise AudioQualityUnavailable("only 16-bit PCM wav is supported")
    samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples.tolist(), rate


def _window_metrics(samples, rate: int, start_ms: int, end_ms: int) -> dict[str, float]:
    import numpy as np  # type: ignore

    array = np.asarray(samples, dtype=np.float32)
    start = max(0, int(start_ms / 1000 * rate))
    end = min(len(array), int(end_ms / 1000 * rate))
    chunk = array[start:end]
    if chunk.size == 0:
        chunk = np.zeros(1, dtype=np.float32)
    peak = float(np.max(np.abs(chunk)))
    rms = float(math.sqrt(float(np.mean(chunk**2)) + 1e-12))
    dbfs = 20.0 * math.log10(max(rms, 1e-6))
    return {
        "rms": round(rms, 5),
        "peak": round(peak, 5),
        "loudnessDbfs": round(dbfs, 2),
        "clippingRatio": round(float(np.mean(np.abs(chunk) >= 0.999)), 5),
        "silenceRatio": round(float(np.mean(np.abs(chunk) < 0.01)), 5),
    }


def analyze_audio(
    path: Path, windows: list[tuple[int, int]]
) -> dict[int, dict[str, float]]:
    """按窗口输出音频客观指标；读取失败即抛出，不返回空指标。"""
    samples, rate = _read_mono(path)
    return {
        index: _window_metrics(samples, rate, start_ms, end_ms)
        for index, (start_ms, end_ms) in enumerate(windows)
    }
