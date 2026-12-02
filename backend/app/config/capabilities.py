from __future__ import annotations

import importlib.util
import shutil
import subprocess
from dataclasses import dataclass, field

from app.config.settings import Settings


@dataclass(frozen=True)
class CapabilityReport:
    """启动与 /readyz 的能力判定结果。ready=False 时 missing 列出全部缺失项。"""

    ready: bool
    missing: list[str] = field(default_factory=list)
    details: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {"ready": self.ready, "missing": list(self.missing), "details": dict(self.details)}


_REQUIRED_BINARIES: tuple[str, ...] = ("ffmpeg", "ffprobe")
_REQUIRED_MODULES: tuple[tuple[str, str], ...] = (
    ("faster_whisper", "faster-whisper"),
    ("paddleocr", "paddleocr"),
    ("paddle", "paddlepaddle"),
    ("cv2", "opencv-python-headless"),
    ("mediapipe", "mediapipe"),
    ("numpy", "numpy"),
    ("weasyprint", "weasyprint"),
    ("boto3", "boto3"),
    ("torch", "torch"),
    ("torchaudio", "torchaudio"),
    ("pyannote.audio", "pyannote.audio"),
    ("sherpa_onnx", "sherpa-onnx"),
)


def _module_available(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def _binary_version(binary: str) -> str | None:
    try:
        completed = subprocess.run(
            [binary, "-version"], capture_output=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    line = completed.stdout.decode("utf-8", errors="replace").splitlines()
    return line[0].strip() if line else None


def check_capabilities(settings: Settings, *, deep: bool | None = None) -> CapabilityReport:
    """检查全部必需能力。缺任一依赖即视为未就绪，调用方必须显式失败。"""
    if deep is None:
        deep = settings.capability_deep_check

    missing: list[str] = []
    details: dict[str, str] = {}

    for binary in _REQUIRED_BINARIES:
        if shutil.which(binary) is None:
            missing.append(f"binary:{binary}")
        else:
            details[binary] = _binary_version(binary) or "ok"

    for module, package in _REQUIRED_MODULES:
        if not _module_available(module):
            missing.append(f"python:{package}")
        else:
            details[package] = "ok"

    if missing or not deep:
        return CapabilityReport(ready=not missing, missing=missing, details=details)

    # 深度学习模型：真正实例化，确保模型权重与运行时可加载。
    try:
        from app.perception.asr import asr_model_chain, load_model_for

        chain = asr_model_chain(settings)
        loaded: str | None = None
        errors: list[str] = []
        for name in chain:
            try:
                load_model_for(name, settings)
                loaded = name
                break
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{name}: {str(exc)[:140]}")
        if loaded is None:
            missing.append(f"asr_model:{','.join(chain)}")
            details["asr"] = "; ".join(errors)[:400]
        else:
            details["asr"] = f"{loaded}@{settings.resolved_asr_device()}" + (
                f" (fallback from {settings.asr_model})" if loaded != settings.asr_model else ""
            )
    except Exception as exc:  # noqa: BLE001 - 汇总为缺失项
        missing.append(f"asr_model:{settings.asr_model}")
        details["asr"] = str(exc)[:300]

    try:
        from app.perception.ocr import warmup

        warmup(settings)
        details["ocr"] = f"{settings.ocr_engine}@{settings.resolved_ocr_device()}"
    except Exception as exc:  # noqa: BLE001
        missing.append(f"ocr_engine:{settings.ocr_engine}")
        details["ocr"] = str(exc)[:300]

    from app.perception.diarization import describe_backend, load_backend, resolve_backend

    backend = resolve_backend(settings)
    try:
        load_backend(settings)
        details["diarization"] = describe_backend(settings)
    except Exception as exc:  # noqa: BLE001
        if backend == "pyannote":
            missing.append(f"diarization_model:{settings.diarization_model}")
        else:
            missing.append(
                "diarization_local_model:"
                f"{settings.resolved_diarization_segmentation_model}"
                f"+{settings.resolved_diarization_embedding_model}"
            )
        details["diarization"] = str(exc)[:300]

    try:
        from app.perception.gesture import warmup as gesture_warmup

        details["gesture"] = gesture_warmup(settings)
    except Exception as exc:  # noqa: BLE001
        missing.append("gesture:mediapipe-hands")
        details["gesture"] = str(exc)[:300]

    try:
        from weasyprint import HTML  # type: ignore

        HTML(string="<p>ok</p>").write_pdf()
        details["pdf"] = "weasyprint"
    except Exception as exc:  # noqa: BLE001
        missing.append("pdf:weasyprint")
        details["pdf"] = str(exc)[:300]

    if settings.rag_mode.lower() == "wgh":
        try:
            from app.integration.wgh_rag import WghRagClient

            models = WghRagClient(settings).list_models()
            if settings.wgh_rag_judge_model not in models:
                missing.append(f"rag_model:{settings.wgh_rag_judge_model}")
            details["rag"] = "ok" if settings.wgh_rag_judge_model in models else "model-missing"
        except Exception as exc:  # noqa: BLE001
            missing.append("rag:unreachable")
            details["rag"] = str(exc)[:300]
    else:
        details["rag"] = "mock(dev only)"

    return CapabilityReport(ready=not missing, missing=missing, details=details)
