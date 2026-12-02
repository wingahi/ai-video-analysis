from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.config.settings import Settings


class AsrUnavailable(RuntimeError):
    pass


@dataclass
class TranscriptSegment:
    start_ms: int
    end_ms: int
    text: str
    confidence: float | None


_models: dict[tuple[str, str, str], object] = {}


def asr_model_chain(settings: Settings) -> list[str]:
    """返回按顺序尝试的模型链；兜底链默认关闭。"""
    chain = [settings.asr_model]
    if settings.asr_fallback_enabled:
        for name in settings.asr_fallback_model_list:
            if name and name not in chain:
                chain.append(name)
    return chain


def load_model_for(model_name: str, settings: Settings):
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError as exc:
        raise AsrUnavailable("faster-whisper is not installed") from exc

    device = settings.resolved_asr_device()
    compute_type = settings.resolved_asr_compute_type()
    key = (model_name, device, compute_type)
    if key not in _models:
        _models[key] = WhisperModel(model_name, device=device, compute_type=compute_type)
    return _models[key]


def load_model(settings: Settings):
    """加载主模型；失败时按配置的兜底链依次尝试。"""
    errors: list[str] = []
    for name in asr_model_chain(settings):
        try:
            return load_model_for(name, settings)
        except Exception as exc:  # noqa: BLE001 - 汇总后由调用方决定失败
            errors.append(f"{name}: {type(exc).__name__}: {str(exc)[:160]}")
    raise AsrUnavailable("; ".join(errors))


def _convert(items) -> list[TranscriptSegment]:
    result: list[TranscriptSegment] = []
    for item in items:
        text = (item.text or "").strip()
        if not text:
            continue
        avg_logprob = getattr(item, "avg_logprob", None)
        confidence = None
        if avg_logprob is not None:
            confidence = round(min(1.0, max(0.0, 1.0 + float(avg_logprob))), 3)
        result.append(
            TranscriptSegment(
                start_ms=int(item.start * 1000),
                end_ms=int(item.end * 1000),
                text=text,
                confidence=confidence,
            )
        )
    return result


def transcribe(audio_path: Path, settings: Settings) -> list[TranscriptSegment]:
    errors: list[str] = []
    for name in asr_model_chain(settings):
        try:
            model = load_model_for(name, settings)
            segments, _info = model.transcribe(  # type: ignore[attr-defined]
                str(audio_path), language="zh", vad_filter=True, beam_size=5
            )
            return _convert(segments)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: {type(exc).__name__}: {str(exc)[:160]}")
    raise AsrUnavailable("; ".join(errors))
