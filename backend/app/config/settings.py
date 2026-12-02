from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # runtime
    app_env: str = "dev"
    api_host: str = "0.0.0.0"
    api_port: int = 18000
    log_level: str = "INFO"

    # database
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:15432/aiva"
    db_pool_size: int = 10
    db_echo: bool = False

    # queue
    redis_url: str = "redis://localhost:16379/0"
    task_queue_backend: str = "dramatiq"
    worker_concurrency: int = 4
    scheduler_enabled: bool = True

    # upload / media
    max_upload_bytes: int = 2 * 1024 * 1024 * 1024
    max_duration_seconds: int = 1800
    allowed_video_formats: str = "mp4,mov,mkv,avi,flv,webm"
    ffmpeg_timeout_seconds: int = 600

    # perception：最优选型，缺能力时启动失败而非降级
    asr_model: str = "small"
    asr_fallback_enabled: bool = False
    asr_fallback_models: str = "medium,base"
    asr_device: str = "auto"  # auto：有 GPU 用 cuda，否则 cpu
    asr_compute_type: str = "auto"  # auto：cuda->float16，cpu->int8
    vision_device: str = "auto"
    vision_sample_fps: float = 2.0
    ocr_engine: str = "paddleocr"
    ocr_device: str = "auto"
    ocr_lang: str = "ch"
    ocr_version: str = ""  # 为空用 PaddleOCR 默认；CPU 上 v4 触发 SIGILL 时可指定 PP-OCRv3
    person_model_path: str = ""  # 为空时使用 mediapipe 内置模型
    gesture_model_complexity: int = 1
    capability_deep_check: bool = True
    skip_capability_check: bool = False  # 仅测试使用

    # 说话人分离：优先 pyannote（需 HF_TOKEN）；无 Token 时自动切到本地开源引擎。
    # 两者输出同一套 SpeakerTurn，缺任一可用引擎即启动/readyz 失败（不降级）。
    diarization_backend: str = "auto"  # auto|pyannote|local
    hf_token: str = ""
    diarization_model: str = "pyannote/speaker-diarization-3.1"
    diarization_device: str = "auto"
    diarization_min_speakers: int | None = None
    diarization_max_speakers: int | None = None
    # 本地兜底：sherpa-onnx（Apache-2.0）+ pyannote 分割 / 3D-Speaker CAM++ 声纹嵌入，
    # 模型随镜像从 GitHub Releases 公开下载，无需任何平台授权，CPU 运行。
    diarization_local_model_dir: str = "/srv/models/diarization"
    diarization_local_segmentation_model: str = ""  # 为空时按 model_dir 推导
    diarization_local_embedding_model: str = ""  # 为空时按 model_dir 推导
    diarization_local_threshold: float = 0.5

    # 评分校准（人工标注样本，不使用造数据）
    calibration_min_samples: int = 10

    # gpu：GPU 优先，部署时开启独立 GPU Worker 池
    gpu_worker_enabled: bool = False
    gpu_device_ids: str = "0"
    gpu_queue: str = "tasks.gpu"

    # live streaming (P2-A)
    stream_segment_seconds: int = 30
    stream_max_consecutive_failures: int = 3
    stream_segment_timeout_seconds: int = 180
    stream_poll_interval_seconds: int = 5

    # object storage
    object_store_backend: str = "auto"  # auto|s3|local
    object_store_local_root: str = "var/objects"
    object_store_url_secret: str = ""  # 为空时回退 WEBHOOK_SECRET
    public_base_url: str = "http://localhost:18000"
    s3_endpoint: str = ""
    s3_bucket: str = "aiva"
    s3_region: str = "us-east-1"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_sse: str = "AES256"
    s3_presign_ttl: int = 900
    s3_lifecycle_video_days: int = 7
    s3_lifecycle_frame_days: int = 30
    s3_lifecycle_report_days: int = 180

    # RAG
    rag_mode: str = "mock"
    wgh_rag_base_url: str = "http://127.0.0.1:8080/v1"
    wgh_rag_api_key: str = ""
    wgh_rag_judge_model: str = "wgh-window-8"
    wgh_rag_judge_models: str = ""
    wgh_rag_timeout_seconds: int = 120
    wgh_rag_judge_runs: int = 3
    wgh_rag_judge_temperature: float = 0.7
    wgh_rag_citation_mode: str = "SINGLE_PASS"
    rag_global_concurrency: int = 4
    judge_max_windows_fast: int = 15
    judge_max_windows_standard: int = 40
    judge_max_windows_deep: int = 80

    # retention
    retention_video_days: int = 7
    retention_frame_days: int = 30
    retention_report_days: int = 180
    retention_model_run_days: int = 30
    retention_audit_days: int = 365

    # webhook
    webhook_secret: str = "dev-webhook-secret"
    webhook_encryption_key: str = ""
    webhook_key_rotation_days: int = 7
    webhook_timeout_seconds: int = 5
    report_template_version: str = "p1-html-v1"
    evidence_url_ttl_seconds: int = 900

    # auth
    auth_token_mode: str = "registry"  # registry|jwt|parse_only；parse_only 仅 dev/test
    default_tenant_id: str = "dev"
    default_api_token: str = "dev-token"
    api_tokens_json: str = ""
    # 与 wgh-rag-system 互通的本地会话凭证（HS256，兼容其 LocalTokenService）
    auth_jwt_secret: str = ""  # 等于对方的 WGH_AUTH_LOCAL_JWT_SECRET，至少 32 字节
    auth_jwt_issuer: str = "wgh-local"
    auth_jwt_audience: str = "wgh-local"
    auth_jwt_ttl_seconds: int = 7200
    auth_jwt_clock_skew_seconds: int = 30
    auth_role_scopes_json: str = ""  # 覆盖默认 roles → scopes 映射

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: Any) -> Any:
        return value.upper() if isinstance(value, str) else value

    @property
    def asr_fallback_model_list(self) -> list[str]:
        return [item.strip() for item in self.asr_fallback_models.split(",") if item.strip()]

    @property
    def is_prod(self) -> bool:
        return self.app_env.lower() in {"prod", "production"}

    @property
    def resolved_object_store_backend(self) -> str:
        backend = self.object_store_backend.strip().lower()
        if backend not in {"auto", "s3", "local"}:
            raise ValueError("OBJECT_STORE_BACKEND must be auto, s3 or local")
        if backend == "auto":
            return "s3" if self.s3_endpoint else "local"
        return backend

    @property
    def allowed_formats(self) -> set[str]:
        return {item.strip().lower() for item in self.allowed_video_formats.split(",") if item.strip()}

    @property
    def api_tokens(self) -> dict[str, dict[str, Any]]:
        """Parse API token registry: token -> {tenant_id, scopes}."""
        mapping: dict[str, dict[str, Any]] = {}
        if self.api_tokens_json.strip():
            raw = json.loads(self.api_tokens_json)
            if not isinstance(raw, dict):
                raise ValueError("API_TOKENS_JSON must be a JSON object")
            for token, item in raw.items():
                if not isinstance(item, dict) or "tenant_id" not in item:
                    raise ValueError(f"invalid token entry: {token!r}")
                scopes = item.get("scopes") or []
                if not isinstance(scopes, list):
                    raise ValueError(f"scopes of token {token!r} must be a list")
                mapping[str(token)] = {
                    "tenant_id": str(item["tenant_id"]),
                    "scopes": {str(scope) for scope in scopes},
                }
        if not mapping and not self.is_prod and self.default_api_token:
            mapping[self.default_api_token] = {
                "tenant_id": self.default_tenant_id,
                "scopes": {"tasks:write", "tasks:read", "videos:delete", "admin"},
            }
        return mapping

    def judge_window_limit(self, profile: str) -> int:
        return {
            "fast": self.judge_max_windows_fast,
            "standard": self.judge_max_windows_standard,
            "deep": self.judge_max_windows_deep,
        }.get(profile, self.judge_max_windows_standard)

    def judge_models(self, default: str | None = None) -> list[str]:
        """判定轮次使用的模型配置序列；未显式配置时退化为单一模型。"""
        items = [item.strip() for item in self.wgh_rag_judge_models.split(",") if item.strip()]
        if items:
            return items
        return [default or self.wgh_rag_judge_model]

    @staticmethod
    def _gpu_available() -> bool:
        try:
            import ctranslate2  # type: ignore

            return ctranslate2.get_cuda_device_count() > 0
        except Exception:
            return False

    def resolved_asr_device(self) -> str:
        if self.asr_device.lower() in {"cuda", "gpu"}:
            return "cuda"
        if self.asr_device.lower() == "auto":
            return "cuda" if self._gpu_available() else "cpu"
        return self.asr_device.lower()

    def resolved_asr_compute_type(self) -> str:
        if self.asr_compute_type.lower() != "auto":
            return self.asr_compute_type
        return "float16" if self.resolved_asr_device() == "cuda" else "int8"

    def resolved_vision_device(self) -> str:
        if self.vision_device.lower() in {"cuda", "gpu"}:
            return "cuda"
        if self.vision_device.lower() == "auto":
            return "cuda" if self._gpu_available() else "cpu"
        return self.vision_device.lower()

    def resolved_ocr_device(self) -> str:
        if self.ocr_device.lower() in {"cuda", "gpu"}:
            return "gpu"
        if self.ocr_device.lower() == "auto":
            return "gpu" if self._gpu_available() else "cpu"
        return self.ocr_device.lower()

    def resolved_diarization_device(self) -> str:
        if self.diarization_device.lower() in {"cuda", "gpu"}:
            return "cuda"
        if self.diarization_device.lower() == "auto":
            try:
                import torch  # type: ignore

                return "cuda" if torch.cuda.is_available() else "cpu"
            except Exception:  # noqa: BLE001
                return "cpu"
        return self.diarization_device.lower()

    @property
    def resolved_diarization_segmentation_model(self) -> str:
        if self.diarization_local_segmentation_model:
            return self.diarization_local_segmentation_model
        return str(
            Path(self.diarization_local_model_dir)
            / "sherpa-onnx-pyannote-segmentation-3-0"
            / "model.onnx"
        )

    @property
    def resolved_diarization_embedding_model(self) -> str:
        if self.diarization_local_embedding_model:
            return self.diarization_local_embedding_model
        return str(
            Path(self.diarization_local_model_dir)
            / "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
        )

    @model_validator(mode="after")
    def _validate(self) -> "Settings":
        if self.max_upload_bytes <= 0:
            raise ValueError("MAX_UPLOAD_BYTES must be positive")
        if self.max_duration_seconds <= 0:
            raise ValueError("MAX_DURATION_SECONDS must be positive")
        if not 1 <= self.wgh_rag_judge_runs <= 5:
            raise ValueError("WGH_RAG_JUDGE_RUNS must be within 1..5")
        if self.rag_global_concurrency <= 0:
            raise ValueError("RAG_GLOBAL_CONCURRENCY must be positive")
        if self.task_queue_backend.lower() != "dramatiq":
            raise ValueError("only dramatiq is supported for TASK_QUEUE_BACKEND")
        if self.rag_mode.lower() not in {"mock", "wgh"}:
            raise ValueError("RAG_MODE must be mock or wgh")
        if self.wgh_rag_citation_mode.upper() not in {"SINGLE_PASS", "TWO_PHASE"}:
            raise ValueError("WGH_RAG_CITATION_MODE must be SINGLE_PASS or TWO_PHASE")
        if self.s3_lifecycle_report_days < self.retention_report_days:
            raise ValueError("S3_LIFECYCLE_REPORT_DAYS must be >= RETENTION_REPORT_DAYS")
        if not 5 <= self.stream_segment_seconds <= 300:
            raise ValueError("STREAM_SEGMENT_SECONDS must be within 5..300")
        if self.stream_max_consecutive_failures <= 0:
            raise ValueError("STREAM_MAX_CONSECUTIVE_FAILURES must be positive")
        if not 0 <= self.gesture_model_complexity <= 1:
            raise ValueError("GESTURE_MODEL_COMPLEXITY must be 0 or 1")
        if self.calibration_min_samples < 3:
            raise ValueError("CALIBRATION_MIN_SAMPLES must be at least 3")
        mode = self.auth_token_mode.strip().lower()
        if mode not in {"registry", "jwt", "parse_only"}:
            raise ValueError("AUTH_TOKEN_MODE must be registry, jwt or parse_only")
        if mode == "jwt" and len(self.auth_jwt_secret.encode("utf-8")) < 32:
            raise ValueError("AUTH_JWT_SECRET (>=32 bytes) is required when AUTH_TOKEN_MODE=jwt")
        if self.is_prod and mode == "parse_only":
            raise ValueError("AUTH_TOKEN_MODE=parse_only is forbidden when APP_ENV=prod")
        if (
            self.diarization_min_speakers is not None
            and self.diarization_max_speakers is not None
            and self.diarization_min_speakers > self.diarization_max_speakers
        ):
            raise ValueError("DIARIZATION_MIN_SPEAKERS must be <= DIARIZATION_MAX_SPEAKERS")
        if self.diarization_backend.strip().lower() not in {"auto", "pyannote", "local"}:
            raise ValueError("DIARIZATION_BACKEND must be auto, pyannote or local")
        if not 0 < self.diarization_local_threshold < 1:
            raise ValueError("DIARIZATION_LOCAL_THRESHOLD must be within (0, 1)")
        if self.is_prod:
            if self.rag_mode.lower() != "wgh":
                raise ValueError("RAG_MODE=mock is forbidden when APP_ENV=prod")
            if self.default_api_token:
                raise ValueError("DEFAULT_API_TOKEN is forbidden when APP_ENV=prod")
            if self.webhook_secret == "dev-webhook-secret":
                raise ValueError("default WEBHOOK_SECRET is forbidden when APP_ENV=prod")
            if self.resolved_object_store_backend == "s3" and not self.s3_endpoint:
                raise ValueError("S3_ENDPOINT is required when S3 object store is used in prod")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
