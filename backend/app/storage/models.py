from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CHAR,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import JSON

JSONType = JSON().with_variant(JSONB, "postgresql")
Timestamp = DateTime(timezone=True)


class Base(DeclarativeBase):
    pass


class VideoAsset(Base):
    __tablename__ = "video_asset"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sha256", name="uq_video_tenant_sha"),
        Index("idx_video_expires", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    source_uri: Mapped[str | None] = mapped_column(Text)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    fps: Mapped[float | None] = mapped_column(Numeric(6, 2))
    codec: Mapped[str | None] = mapped_column(String(32))
    has_audio: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="zh-CN")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="READY")
    expires_at: Mapped[datetime | None] = mapped_column(Timestamp)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class AnalysisTask(Base):
    __tablename__ = "analysis_task"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_task_idem"),
        Index("idx_task_status", "status", "priority", "created_at"),
        Index("idx_task_video", "video_id"),
        Index("idx_task_tenant", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    video_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("video_asset.id", ondelete="CASCADE"), nullable=False
    )
    rule_pack_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_pack_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    profile: Mapped[str] = mapped_column(String(16), nullable=False, default="standard")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="CREATED")
    current_stage: Mapped[str | None] = mapped_column(String(32))
    resume_stage: Mapped[str | None] = mapped_column(String(32))
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="normal")
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    idempotency_request_hash: Mapped[str | None] = mapped_column(CHAR(64))
    callback_url: Mapped[str | None] = mapped_column(Text)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    heartbeat_at: Mapped[datetime | None] = mapped_column(Timestamp)
    transcript_key: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_msg: Mapped[str | None] = mapped_column(Text)
    token_in: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    token_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False, default=0)
    trace_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(Timestamp)
    finished_at: Mapped[datetime | None] = mapped_column(Timestamp)


class TaskStage(Base):
    __tablename__ = "task_stage"
    __table_args__ = (UniqueConstraint("task_id", "stage", "attempt", name="uq_stage_attempt"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_task.id", ondelete="CASCADE"), nullable=False
    )
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    started_at: Mapped[datetime | None] = mapped_column(Timestamp)
    finished_at: Mapped[datetime | None] = mapped_column(Timestamp)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_msg: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class MediaSegment(Base):
    __tablename__ = "media_segment"
    __table_args__ = (UniqueConstraint("task_id", "seq", name="uq_segment_seq"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_task.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    shot_id: Mapped[str | None] = mapped_column(String(64))
    keyframe_key: Mapped[str | None] = mapped_column(Text)
    audio_key: Mapped[str | None] = mapped_column(Text)
    asr_text: Mapped[str | None] = mapped_column(Text)
    ocr_text: Mapped[str | None] = mapped_column(Text)
    metrics_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class PersonTrack(Base):
    __tablename__ = "person_track"
    __table_args__ = (UniqueConstraint("task_id", "person_key", name="uq_person_key"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_task.id", ondelete="CASCADE"), nullable=False
    )
    person_key: Mapped[str] = mapped_column(String(32), nullable=False)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    screen_time_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    screen_time_ratio: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False)
    face_visibility_ratio: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False)
    thumbnail_key: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False, default=0.8)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class PersonObservation(Base):
    __tablename__ = "person_observation"
    __table_args__ = (
        UniqueConstraint("task_id", "person_track_id", "segment_id", name="uq_observation"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_task.id", ondelete="CASCADE"), nullable=False
    )
    person_track_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("person_track.id", ondelete="CASCADE"), nullable=False
    )
    segment_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("media_segment.id", ondelete="CASCADE"), nullable=False
    )
    emotion_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    gesture_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    gaze_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    posture_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    confidence: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False, default=0.8)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class ModelRun(Base):
    __tablename__ = "model_run"
    __table_args__ = (UniqueConstraint("task_id", "stage", "run_no", name="uq_model_run"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_task.id", ondelete="CASCADE"), nullable=False
    )
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    run_no: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    input_hash: Mapped[str | None] = mapped_column(CHAR(64))
    output_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    tokens_in: Mapped[int | None] = mapped_column(Integer)
    tokens_out: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="SUCCESS")
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class RuleCitation(Base):
    __tablename__ = "rule_citation"
    __table_args__ = (Index("idx_citation_task", "task_id", "rule_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_task.id", ondelete="CASCADE"), nullable=False
    )
    segment_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("media_segment.id", ondelete="SET NULL")
    )
    model_run_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("model_run.id", ondelete="SET NULL")
    )
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str | None] = mapped_column(String(256))
    severity: Mapped[str | None] = mapped_column(String(8))
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    verification: Mapped[str] = mapped_column(String(16), nullable=False, default="MODEL_CITED")
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class Finding(Base):
    __tablename__ = "finding"
    __table_args__ = (
        Index("idx_finding_task", "task_id", "category", "start_ms"),
        Index("idx_finding_person", "task_id", "person_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_task.id", ondelete="CASCADE"), nullable=False
    )
    person_id: Mapped[str | None] = mapped_column(String(32))
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    sub_category: Mapped[str | None] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(8), nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False)
    agreement: Mapped[float | None] = mapped_column(Numeric(4, 3))
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    rule_refs_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    decision: Mapped[str] = mapped_column(String(8), nullable=False, default="REVIEW")
    human_decision: Mapped[str | None] = mapped_column(String(16))
    human_reason: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(Timestamp)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class QualityScore(Base):
    __tablename__ = "quality_score"
    __table_args__ = (
        UniqueConstraint("task_id", "person_id", "dimension", name="uq_quality_score"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_task.id", ondelete="CASCADE"), nullable=False
    )
    person_id: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    dimension: Mapped[str] = mapped_column(String(16), nullable=False)
    score: Mapped[float | None] = mapped_column(Numeric(5, 2))
    grade: Mapped[str | None] = mapped_column(String(1))
    detail_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class Report(Base):
    __tablename__ = "report"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("analysis_task.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False)
    template_version: Mapped[str | None] = mapped_column(String(32))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    generated_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class CallbackDelivery(Base):
    __tablename__ = "callback_delivery"
    __table_args__ = (Index("idx_callback_retry", "status", "next_retry_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_task.id", ondelete="CASCADE"), nullable=False
    )
    event_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    next_retry_at: Mapped[datetime | None] = mapped_column(Timestamp)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        Timestamp, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class WebhookKey(Base):
    __tablename__ = "webhook_key"
    __table_args__ = (
        UniqueConstraint("tenant_id", "key_id", name="uq_webhook_key"),
        Index("idx_webhook_key_active", "tenant_id", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    key_id: Mapped[str] = mapped_column(String(64), nullable=False)
    secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")
    overlap_until: Mapped[datetime | None] = mapped_column(Timestamp)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())
    retired_at: Mapped[datetime | None] = mapped_column(Timestamp)


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (
        Index("idx_audit_created", "created_at"),
        Index("idx_audit_tenant", "tenant_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource: Mapped[str] = mapped_column(String(256), nullable=False)
    detail_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class StreamSource(Base):
    __tablename__ = "stream_source"
    __table_args__ = (Index("idx_stream_status", "status", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    profile: Mapped[str] = mapped_column(String(16), nullable=False, default="standard")
    rule_pack_id: Mapped[str | None] = mapped_column(String(64))
    segment_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())
    stopped_at: Mapped[datetime | None] = mapped_column(Timestamp)


class StreamSegment(Base):
    __tablename__ = "stream_segment"
    __table_args__ = (
        UniqueConstraint("stream_id", "seq", name="uq_stream_segment_seq"),
        Index("idx_stream_segment_task", "task_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    stream_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("stream_source.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    object_key: Mapped[str | None] = mapped_column(Text)
    task_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("analysis_task.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    started_at: Mapped[datetime | None] = mapped_column(Timestamp)
    finished_at: Mapped[datetime | None] = mapped_column(Timestamp)
    error_msg: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class SpeakerTurn(Base):
    __tablename__ = "speaker_turn"
    __table_args__ = (Index("idx_speaker_turn_task", "task_id", "start_ms"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_task.id", ondelete="CASCADE"), nullable=False
    )
    speaker: Mapped[str] = mapped_column(String(32), nullable=False)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    confidence: Mapped[float | None] = mapped_column(Numeric(4, 3))
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class ScoringSample(Base):
    """人工标注样本：整体分必须真实填写，维度分为可选的人工评分。"""

    __tablename__ = "scoring_sample"
    __table_args__ = (
        UniqueConstraint("tenant_id", "task_id", "evaluator", name="uq_scoring_sample_task_evaluator"),
        Index("idx_scoring_sample_tenant", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_task.id", ondelete="CASCADE"), nullable=False
    )
    evaluator: Mapped[str] = mapped_column(String(64), nullable=False)
    overall_score: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    grade: Mapped[str | None] = mapped_column(String(2))
    dimension_scores: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    notes: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="MANUAL")
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class CalibrationRun(Base):
    __tablename__ = "calibration_run"
    __table_args__ = (Index("idx_calibration_tenant", "tenant_id", "status", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="COMPUTED")
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())
    activated_at: Mapped[datetime | None] = mapped_column(Timestamp)


class EvalDataset(Base):
    __tablename__ = "eval_dataset"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_eval_dataset_name"),
        Index("idx_eval_dataset_tenant", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    rule_pack_id: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class EvalSample(Base):
    __tablename__ = "eval_sample"
    __table_args__ = (
        UniqueConstraint("dataset_id", "task_id", "labeler", name="uq_eval_sample"),
        Index("idx_eval_sample_dataset", "dataset_id", "split"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("eval_dataset.id", ondelete="CASCADE"), nullable=False
    )
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_task.id", ondelete="CASCADE"), nullable=False
    )
    labeler: Mapped[str] = mapped_column(String(64), nullable=False)
    split: Mapped[str] = mapped_column(String(8), nullable=False, default="TEST")
    ground_truth_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())


class EvalRun(Base):
    __tablename__ = "eval_run"
    __table_args__ = (Index("idx_eval_run_dataset", "dataset_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("eval_dataset.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    report_key: Mapped[str | None] = mapped_column(Text)
    error_msg: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    started_at: Mapped[datetime | None] = mapped_column(Timestamp)
    finished_at: Mapped[datetime | None] = mapped_column(Timestamp)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False, server_default=func.now())
