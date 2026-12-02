from __future__ import annotations

import os
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.config.settings import Settings


class DiarizationUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class SpeakerTurn:
    speaker: str
    start_ms: int
    end_ms: int
    confidence: float | None = None


_pipelines: dict[str, object] = {}
_local_engines: dict[str, object] = {}


def _hf_token(settings: Settings) -> str | None:
    return (
        settings.hf_token
        or os.environ.get("HF_TOKEN")
        or os.environ.get("HUGGINGFACE_TOKEN")
        or None
    )


def _pyannote_available(settings: Settings) -> bool:
    """有 HF_TOKEN 或本地已有 pyannote 模型目录时走 pyannote。"""
    return bool(_hf_token(settings)) or Path(settings.diarization_model).exists()


def resolve_backend(settings: Settings) -> str:
    """返回实际使用的引擎：pyannote 或 local。

    auto：有 HF_TOKEN（或本地 pyannote 模型）走 pyannote，否则自动切本地开源引擎。
    """
    backend = settings.diarization_backend.strip().lower()
    if backend != "auto":
        return backend
    return "pyannote" if _pyannote_available(settings) else "local"


def describe_backend(settings: Settings) -> str:
    """能力预检/日志用的后端描述。"""
    backend = resolve_backend(settings)
    if backend == "pyannote":
        return f"pyannote:{settings.diarization_model}@{settings.resolved_diarization_device()}"
    segmentation = Path(settings.resolved_diarization_segmentation_model).name
    embedding = Path(settings.resolved_diarization_embedding_model).name
    return f"local:sherpa-onnx:{segmentation}+{embedding}@cpu"


def load_backend(settings: Settings) -> str:
    """按选型加载引擎；选不到可用引擎时抛 DiarizationUnavailable（不降级）。"""
    backend = resolve_backend(settings)
    if backend == "pyannote":
        load_pipeline(settings)
    else:
        load_local_engine(settings)
    return backend


def load_pipeline(settings: Settings):
    """加载 pyannote 说话人分离管线；缺依赖、缺 Token 或模型不可用时直接失败。"""
    try:
        from pyannote.audio import Pipeline  # type: ignore
    except ImportError as exc:
        raise DiarizationUnavailable("pyannote.audio is not installed") from exc

    device = settings.resolved_diarization_device()
    key = f"{settings.diarization_model}@{device}"
    if key in _pipelines:
        return _pipelines[key]

    model = settings.diarization_model
    token = _hf_token(settings)
    if not token and not Path(model).exists():
        raise DiarizationUnavailable(
            "HF_TOKEN is required to download the pyannote diarization model"
        )
    try:
        if token:
            try:
                pipeline = Pipeline.from_pretrained(model, token=token)
            except TypeError:
                pipeline = Pipeline.from_pretrained(model, use_auth_token=token)
        else:
            pipeline = Pipeline.from_pretrained(model)
    except Exception as exc:  # noqa: BLE001
        raise DiarizationUnavailable(f"cannot load diarization model {model}: {exc}") from exc

    if device == "cuda":
        try:
            import torch  # type: ignore

            pipeline.to(torch.device("cuda"))  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            raise DiarizationUnavailable(f"cannot move diarization pipeline to cuda: {exc}") from exc

    _pipelines[key] = pipeline
    return pipeline


def load_local_engine(settings: Settings):
    """加载本地 sherpa-onnx 说话人分离引擎（CPU）。

    模型：pyannote segmentation-3.0（ONNX 转换，MIT）用于分割，
    3D-Speaker CAM++ zh/en（Apache-2.0）用于声纹嵌入；均为公开下载、无需授权。
    """
    try:
        import sherpa_onnx  # type: ignore
    except ImportError as exc:
        raise DiarizationUnavailable(
            "sherpa-onnx is not installed; local diarization fallback is unavailable"
        ) from exc

    segmentation_model = Path(settings.resolved_diarization_segmentation_model)
    embedding_model = Path(settings.resolved_diarization_embedding_model)
    missing = [str(path) for path in (segmentation_model, embedding_model) if not path.is_file()]
    if missing:
        raise DiarizationUnavailable(
            "local diarization model files are missing: " + ", ".join(missing)
        )

    key = "|".join(
        [
            str(segmentation_model),
            str(embedding_model),
            str(settings.diarization_local_threshold),
            str(settings.diarization_min_speakers),
            str(settings.diarization_max_speakers),
        ]
    )
    if key in _local_engines:
        return _local_engines[key]

    # sherpa-onnx 只支持「固定簇数」或「阈值聚类」二选一：
    # 仅当 min_speakers == max_speakers 时按固定簇数处理，否则按相似度阈值聚类。
    num_clusters = -1
    if (
        settings.diarization_min_speakers is not None
        and settings.diarization_max_speakers is not None
        and settings.diarization_min_speakers == settings.diarization_max_speakers
    ):
        num_clusters = settings.diarization_max_speakers

    try:
        config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
            segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
                pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                    model=str(segmentation_model)
                ),
                num_threads=2,
                provider="cpu",
            ),
            embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                model=str(embedding_model),
                num_threads=2,
                provider="cpu",
            ),
            clustering=sherpa_onnx.FastClusteringConfig(
                num_clusters=num_clusters,
                threshold=settings.diarization_local_threshold,
            ),
        )
        engine = sherpa_onnx.OfflineSpeakerDiarization(config)
    except Exception as exc:  # noqa: BLE001
        raise DiarizationUnavailable(
            f"cannot initialize local diarization engine: {exc}"
        ) from exc

    if getattr(engine, "sample_rate", 16000) != 16000:
        raise DiarizationUnavailable("local diarization engine expects a different sample rate")

    _local_engines[key] = engine
    return engine


def _read_wav_16k(audio_path: Path) -> np.ndarray:
    """读取 16kHz/16bit PCM WAV；本地引擎要求单声道 16k 输入。"""
    try:
        with wave.open(str(audio_path), "rb") as handle:
            channels = handle.getnchannels()
            sample_rate = handle.getframerate()
            sample_width = handle.getsampwidth()
            frames = handle.readframes(handle.getnframes())
    except (wave.Error, OSError) as exc:
        raise DiarizationUnavailable(
            f"cannot read audio for local diarization: {exc}"
        ) from exc
    if sample_rate != 16000:
        raise DiarizationUnavailable(
            f"local diarization expects 16kHz audio, got {sample_rate}Hz"
        )
    if sample_width != 2:
        raise DiarizationUnavailable(
            f"local diarization expects 16-bit PCM, got {sample_width * 8}-bit"
        )
    samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1).astype(np.float32)
    if samples.size == 0:
        raise DiarizationUnavailable("audio is empty; cannot run local diarization")
    return samples


def _diarize_pyannote(audio_path: Path, settings: Settings) -> list[SpeakerTurn]:
    pipeline = load_pipeline(settings)
    kwargs: dict[str, int] = {}
    if settings.diarization_min_speakers:
        kwargs["min_speakers"] = settings.diarization_min_speakers
    if settings.diarization_max_speakers:
        kwargs["max_speakers"] = settings.diarization_max_speakers
    output = pipeline(str(audio_path), **kwargs)  # type: ignore[operator]

    turns: list[SpeakerTurn] = []
    for turn, _track, speaker in output.itertracks(yield_label=True):
        start_ms = int(round(float(turn.start) * 1000))
        end_ms = int(round(float(turn.end) * 1000))
        if end_ms <= start_ms:
            continue
        turns.append(
            SpeakerTurn(
                speaker=str(speaker),
                start_ms=max(0, start_ms),
                end_ms=max(0, end_ms),
            )
        )
    turns.sort(key=lambda item: (item.start_ms, item.end_ms))
    return turns


def _diarize_local(audio_path: Path, settings: Settings) -> list[SpeakerTurn]:
    engine = load_local_engine(settings)
    samples = _read_wav_16k(Path(audio_path))
    try:
        result = engine.process(samples)  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001
        raise DiarizationUnavailable(f"local diarization failed: {exc}") from exc

    turns: list[SpeakerTurn] = []
    for segment in result.sort_by_start_time():
        start_ms = int(round(float(segment.start) * 1000))
        end_ms = int(round(float(segment.end) * 1000))
        if end_ms <= start_ms:
            continue
        confidence = float(getattr(segment, "confidence", 0.0) or 0.0)
        turns.append(
            SpeakerTurn(
                speaker=f"SPEAKER_{int(segment.speaker):02d}",
                start_ms=max(0, start_ms),
                end_ms=max(0, end_ms),
                confidence=round(confidence, 4) if confidence > 0 else None,
            )
        )
    turns.sort(key=lambda item: (item.start_ms, item.end_ms))
    return turns


def diarize(audio_path: Path, settings: Settings) -> list[SpeakerTurn]:
    if resolve_backend(settings) == "pyannote":
        return _diarize_pyannote(audio_path, settings)
    return _diarize_local(audio_path, settings)


def assign_speaker(
    start_ms: int, end_ms: int, turns: list[SpeakerTurn]
) -> tuple[str | None, float]:
    """按时间重叠最长原则把转写片段归到说话人；返回 (speaker, overlapRatio)。"""
    duration = max(1, end_ms - start_ms)
    best_speaker: str | None = None
    best_overlap = 0
    for turn in turns:
        overlap = min(end_ms, turn.end_ms) - max(start_ms, turn.start_ms)
        if overlap > best_overlap:
            best_overlap = overlap
            best_speaker = turn.speaker
    return best_speaker, round(best_overlap / duration, 4)


def summarize(turns: list[SpeakerTurn], duration_ms: int) -> list[dict[str, object]]:
    duration = max(1, duration_ms)
    totals: dict[str, int] = {}
    counts: dict[str, int] = {}
    for turn in turns:
        totals[turn.speaker] = totals.get(turn.speaker, 0) + (turn.end_ms - turn.start_ms)
        counts[turn.speaker] = counts.get(turn.speaker, 0) + 1
    return [
        {
            "speakerId": speaker,
            "speakingMs": speaking_ms,
            "speakingRatio": round(min(1.0, speaking_ms / duration), 4),
            "turnCount": counts[speaker],
        }
        for speaker, speaking_ms in sorted(totals.items(), key=lambda item: item[1], reverse=True)
    ]
