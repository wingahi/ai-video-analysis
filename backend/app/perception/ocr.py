from __future__ import annotations

from pathlib import Path

from app.config.settings import Settings


class OcrUnavailable(RuntimeError):
    pass


_engines: dict[tuple[str, str, str], object] = {}


def _engine(settings: Settings):
    device = settings.resolved_ocr_device()
    key = (settings.ocr_engine.lower(), settings.ocr_lang, device)
    if key in _engines:
        return _engines[key]
    engine = settings.ocr_engine.lower()
    if engine == "paddleocr":
        try:
            from paddleocr import PaddleOCR  # type: ignore
        except ImportError as exc:
            raise OcrUnavailable("paddleocr is not installed") from exc
        kwargs: dict[str, object] = {
            "use_angle_cls": True,
            "lang": settings.ocr_lang,
            "use_gpu": device == "gpu",
            "show_log": False,
        }
        if settings.ocr_version:
            kwargs["ocr_version"] = settings.ocr_version
        instance = PaddleOCR(**kwargs)  # type: ignore[arg-type]
    elif engine == "rapidocr":
        try:
            from rapidocr_onnxruntime import RapidOCR  # type: ignore
        except ImportError as exc:
            raise OcrUnavailable("rapidocr is not installed") from exc
        instance = RapidOCR()
    else:
        raise OcrUnavailable(f"unsupported OCR engine {settings.ocr_engine}")
    _engines[key] = instance
    return instance


def warmup(settings: Settings) -> None:
    """启动预检：实例化 OCR 引擎并跑一次空图，确保运行时可用。"""
    import numpy as np

    engine = _engine(settings)
    blank = np.zeros((32, 32, 3), dtype=np.uint8)
    if settings.ocr_engine.lower() == "paddleocr":
        engine.ocr(blank, cls=True)  # type: ignore[attr-defined]
    else:
        engine(blank)  # type: ignore[operator]


def ocr_image(path: Path, settings: Settings, min_confidence: float = 0.5) -> list[dict]:
    engine = _engine(settings)
    entries: list[dict] = []
    if settings.ocr_engine.lower() == "paddleocr":
        pages = engine.ocr(str(path), cls=True)  # type: ignore[attr-defined]
        for page in pages or []:
            for item in page or []:
                box, (text, score) = item[0], item[1]
                if score >= min_confidence and text.strip():
                    entries.append({"text": text.strip(), "confidence": float(score), "box": box})
    else:
        result, _elapsed = engine(str(path))  # type: ignore[operator]
        for item in result or []:
            box, text, score = item[0], item[1], item[2]
            if float(score) >= min_confidence and str(text).strip():
                entries.append({"text": str(text).strip(), "confidence": float(score), "box": box})
    return entries
