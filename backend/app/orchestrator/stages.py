from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config.settings import Settings
from app.integration.object_store import ObjectStore
from app.media.preprocess import MediaProcessingError, preprocess_video
from app.orchestrator.errors import StageError
from app.perception.asr import AsrUnavailable, transcribe
from app.perception.audio_quality import AudioQualityUnavailable, analyze_audio
from app.perception.diarization import (
    DiarizationUnavailable,
    SpeakerTurn as DiarizedSpeaker,
    assign_speaker,
    diarize,
    summarize as summarize_speakers,
)
from app.perception.gesture import GestureUnavailable, detect_gestures
from app.perception.metrics import VisionUnavailable, frame_metrics, visual_flags
from app.perception.ocr import OcrUnavailable, ocr_image
from app.perception.person import (
    PersonAnalysisUnavailable,
    Tracker,
    analyze_keyframe,
)
from app.report.assembler import build_report, persist_report
from app.report.calibration import config_from_json
from app.report.scoring import score_from_segments
from app.storage.ids import new_id
from app.storage.models import (
    AnalysisTask,
    CalibrationRun,
    Finding,
    MediaSegment,
    ModelRun,
    PersonObservation,
    PersonTrack,
    SpeakerTurn,
    VideoAsset,
)


def _load_video(session: Session, task: AnalysisTask) -> VideoAsset:
    video = session.get(VideoAsset, task.video_id)
    if video is None:
        raise StageError("SOURCE_MISSING", "video asset is missing")
    return video


def handle_ingesting(
    session: Session, task: AnalysisTask, settings: Settings, store: ObjectStore, work: Path
) -> None:
    video = _load_video(session, task)
    if not store.exists(video.storage_key):
        raise StageError("SOURCE_MISSING", "source object is missing")
    task.started_at = task.started_at or datetime.now(UTC)


def handle_preprocessing(
    session: Session, task: AnalysisTask, settings: Settings, store: ObjectStore, work: Path
) -> None:
    video = _load_video(session, task)
    source = work / "source.bin"
    store.download(video.storage_key, source)
    try:
        result = preprocess_video(
            video_path=source,
            task_id=task.id,
            duration_ms=video.duration_ms,
            has_audio=video.has_audio,
            work_dir=work,
            store=store,
            settings=settings,
        )
    except MediaProcessingError as exc:
        raise StageError(exc.code, exc.message) from exc

    session.execute(delete(MediaSegment).where(MediaSegment.task_id == task.id))
    for seq, window in enumerate(result.windows):
        session.add(
            MediaSegment(
                id=window.segment_id,
                task_id=task.id,
                seq=seq,
                start_ms=window.start_ms,
                end_ms=window.end_ms,
                keyframe_key=window.keyframe_key,
                audio_key=result.audio_key,
                metrics_json={},
            )
        )


def handle_transcribing(
    session: Session, task: AnalysisTask, settings: Settings, store: ObjectStore, work: Path
) -> None:
    video = _load_video(session, task)
    if not video.has_audio:
        raise StageError("NO_AUDIO_STREAM", "source video has no audio stream")
    audio_key = f"tasks/{task.id}/audio.wav"
    if not store.exists(audio_key):
        raise StageError("SOURCE_MISSING", "extracted audio object is missing")

    audio_path = work / "audio.wav"
    store.download(audio_key, audio_path)
    try:
        segments = transcribe(audio_path, settings)
    except AsrUnavailable as exc:
        raise StageError("ASR_UNAVAILABLE", str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise StageError("ASR_FAILED", str(exc)[:300]) from exc
    if not segments:
        raise StageError("ASR_FAILED", "ASR produced no speech segments")

    try:
        turns = diarize(audio_path, settings)
    except DiarizationUnavailable as exc:
        raise StageError("DIARIZATION_UNAVAILABLE", str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise StageError("DIARIZATION_FAILED", str(exc)[:300]) from exc
    if not turns:
        raise StageError("DIARIZATION_FAILED", "diarization produced no speaker turns")

    assignments = [assign_speaker(item.start_ms, item.end_ms, turns) for item in segments]
    payload = {
        "language": "zh-CN",
        "segments": [
            {
                "startMs": item.start_ms,
                "endMs": item.end_ms,
                "text": item.text,
                "confidence": item.confidence,
                "speaker": speaker,
                "speakerOverlap": overlap,
            }
            for item, (speaker, overlap) in zip(segments, assignments)
        ],
        "speakers": summarize_speakers(turns, video.duration_ms),
    }
    transcript_key = f"tasks/{task.id}/transcript.json"
    store.put_bytes(
        transcript_key,
        json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        "application/json",
    )
    task.transcript_key = transcript_key

    session.execute(delete(SpeakerTurn).where(SpeakerTurn.task_id == task.id))
    for turn in turns:
        session.add(
            SpeakerTurn(
                id=new_id("spk"),
                task_id=task.id,
                speaker=turn.speaker,
                start_ms=turn.start_ms,
                end_ms=turn.end_ms,
                confidence=turn.confidence,
            )
        )

    windows = list(
        session.scalars(select(MediaSegment).where(MediaSegment.task_id == task.id))
    )
    for window in windows:
        texts = [
            item.text
            for item in segments
            if item.end_ms > window.start_ms and item.start_ms < window.end_ms
        ]
        window.asr_text = " ".join(texts) if texts else None


def handle_perceiving(
    session: Session, task: AnalysisTask, settings: Settings, store: ObjectStore, work: Path
) -> None:
    video = _load_video(session, task)
    windows = list(
        session.scalars(
            select(MediaSegment).where(MediaSegment.task_id == task.id).order_by(MediaSegment.seq)
        )
    )
    if not windows:
        raise StageError("MEDIA_PROCESSING_FAILED", "no analysis windows were produced")

    audio_path = work / "audio.wav"
    audio_key = f"tasks/{task.id}/audio.wav"
    if not store.exists(audio_key):
        raise StageError("SOURCE_MISSING", "extracted audio object is missing")
    store.download(audio_key, audio_path)
    try:
        audio_metrics = analyze_audio(
            audio_path, [(window.start_ms, window.end_ms) for window in windows]
        )
    except AudioQualityUnavailable as exc:
        raise StageError("MEDIA_PROCESSING_FAILED", str(exc)) from exc

    tracker = Tracker()
    observations: list[tuple[str, str, dict, dict, dict, dict, float]] = []
    person_seen = False

    for index, window in enumerate(windows):
        if not window.keyframe_key:
            raise StageError("MEDIA_PROCESSING_FAILED", f"window {window.id} has no keyframe")
        frame_path = work / f"{window.id}.jpg"
        store.download(window.keyframe_key, frame_path)

        try:
            metrics = frame_metrics(frame_path)
        except VisionUnavailable as exc:
            raise StageError("VISION_UNAVAILABLE", str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise StageError("VISION_FAILED", str(exc)[:300]) from exc

        flags = visual_flags(metrics)
        for flag in flags:
            flag["startMs"] = window.start_ms
            flag["endMs"] = window.end_ms
        metrics["visualFlags"] = flags

        try:
            detections = analyze_keyframe(frame_path, settings)
        except PersonAnalysisUnavailable as exc:
            raise StageError("VISION_UNAVAILABLE", str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise StageError("VISION_FAILED", str(exc)[:300]) from exc
        if detections:
            person_seen = True

        try:
            gestures = [item.as_dict() for item in detect_gestures(frame_path, settings)]
        except GestureUnavailable as exc:
            raise StageError("GESTURE_UNAVAILABLE", str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise StageError("GESTURE_FAILED", str(exc)[:300]) from exc
        metrics["gestures"] = gestures

        assigned = tracker.assign(detections, window.start_ms, window.end_ms)
        if assigned and gestures:
            assigned[0][1].gesture["fineGrained"] = gestures
        metrics["persons"] = [
            {
                "personKey": key,
                "confidence": detection.confidence,
                "faceVisible": detection.face_box is not None,
                "expression": detection.expression,
                "gesture": detection.gesture,
                "gaze": detection.gaze,
                "posture": detection.posture,
            }
            for key, detection in assigned
        ]
        for key, detection in assigned:
            observations.append(
                (
                    key,
                    window.id,
                    detection.expression,
                    detection.gesture,
                    detection.gaze,
                    detection.posture,
                    detection.confidence,
                )
            )

        try:
            texts = ocr_image(frame_path, settings)
        except OcrUnavailable as exc:
            raise StageError("OCR_UNAVAILABLE", str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise StageError("OCR_FAILED", str(exc)[:300]) from exc
        window.ocr_text = "\n".join(item["text"] for item in texts) or None

        metrics["audio"] = audio_metrics.get(index, {})
        window.metrics_json = metrics

    if not person_seen:
        raise StageError("NO_PERSON_DETECTED", "no person was detected in any analysis window")

    # 人物轨迹落库（匿名 person_key，不做身份识别）
    duration_ms = max(video.duration_ms, 1)
    track_rows: dict[str, PersonTrack] = {}
    for summary in tracker.summary():
        track_rows[summary.person_key] = PersonTrack(
            id=new_id("pt"),
            task_id=task.id,
            person_key=summary.person_key,
            start_ms=summary.first_ms,
            end_ms=summary.last_ms,
            screen_time_ms=summary.screen_time_ms,
            screen_time_ratio=round(min(1.0, summary.screen_time_ms / duration_ms), 4),
            face_visibility_ratio=round(
                min(1.0, summary.face_visible_ms / max(summary.screen_time_ms, 1)), 4
            ),
            thumbnail_key=None,
            confidence=summary.confidence,
        )
    for row in track_rows.values():
        session.add(row)
    session.flush()

    for key, segment_id, expression, gesture, gaze, posture, confidence in observations:
        track = track_rows[key]
        session.add(
            PersonObservation(
                task_id=task.id,
                person_track_id=track.id,
                segment_id=segment_id,
                emotion_json=expression,
                gesture_json=gesture,
                gaze_json=gaze,
                posture_json=posture,
                confidence=confidence,
            )
        )


def handle_retrieving_rules(
    session: Session, task: AnalysisTask, settings: Settings, store: ObjectStore, work: Path
) -> None:
    snapshot = task.rule_pack_snapshot or {}
    if not snapshot.get("windowModel"):
        raise StageError("RULE_PACK_SNAPSHOT_INVALID", "rule pack snapshot lacks windowModel")
    config = snapshot.get("config") or {}
    rules = config.get("rules") or []
    if not rules:
        raise StageError("RULE_PACK_SNAPSHOT_INVALID", "rule pack snapshot has no rules")
    seen: set[str] = set()
    for rule in rules:
        rule_id = str(rule.get("ruleId") or "").strip()
        if not rule_id:
            raise StageError("RULE_PACK_SNAPSHOT_INVALID", "rule is missing ruleId")
        if rule_id in seen:
            raise StageError("RULE_PACK_SNAPSHOT_INVALID", f"duplicate ruleId {rule_id}")
        seen.add(rule_id)


def _judge_meta(
    *, runs: int, models: list[str], rule_count: int, temperature: float
) -> dict:
    """把投票口径写进报告，避免 agreement 被误读成独立交叉验证。"""
    single_model = len({item for item in models}) <= 1
    return {
        "runs": runs,
        "models": models,
        "ruleOrderPerturbed": runs > 1 and rule_count > 1,
        "temperature": temperature,
        "temperatureNote": (
            "上游按窗口绑定的模型配置采样；请求级 temperature 仅透传，wgh 当前不生效，"
            "温度差异由轮换的模型配置提供"
        ),
        "scope": "single-model" if single_model else "multi-model",
        "note": (
            "agreement 仅衡量同一模型配置下多次采样的稳定性，不等价于独立模型交叉验证"
            if single_model
            else "agreement 来自多模型配置与规则顺序扰动后的投票"
        ),
    }


def handle_judging(
    session: Session, task: AnalysisTask, settings: Settings, store: ObjectStore, work: Path
) -> None:
    if settings.rag_mode.lower() == "mock":
        # 仅开发/测试显式模式；生产由 Settings 拒绝。不参与一致性投票。
        session.add(
            ModelRun(
                id=new_id("run"),
                task_id=task.id,
                stage="JUDGING",
                run_no=1,
                provider="mock",
                model="mock-judge",
                prompt_version=str((task.rule_pack_snapshot or {}).get("promptVersion") or ""),
                input_hash=None,
                output_json={"findings": [], "noFindingReason": "MOCK_MODE"},
                latency_ms=0,
                tokens_in=0,
                tokens_out=0,
                status="SUCCESS",
            )
        )
        return

    from app.integration.wgh_rag import WghRagClient
    from app.judge.grounding import screen_finding
    from app.judge.rag_judge import aggregate_window, judge_window
    from app.storage.models import RuleCitation

    # 重试时先清理本阶段旧产物，避免 model_run/finding 唯一键冲突
    session.execute(delete(ModelRun).where(ModelRun.task_id == task.id))
    session.execute(delete(Finding).where(Finding.task_id == task.id))
    session.execute(delete(RuleCitation).where(RuleCitation.task_id == task.id))

    windows = list(
        session.scalars(
            select(MediaSegment).where(MediaSegment.task_id == task.id).order_by(MediaSegment.seq)
        )
    )
    selected = [
        window
        for window in windows
        if window.asr_text
        or window.ocr_text
        or (window.metrics_json or {}).get("visualFlags")
        or (window.metrics_json or {}).get("persons")
    ]
    budget = settings.judge_window_limit(task.profile)
    selected = selected[:budget]
    if not selected:
        raise StageError("NO_JUDGE_WINDOWS", "no window carries judgeable signals")

    snapshot = task.rule_pack_snapshot or {}
    config = snapshot.get("config") or {}
    rules = config.get("rules") or []
    if not rules:
        raise StageError("RULE_PACK_SNAPSHOT_INVALID", "rule pack snapshot has no rules")
    rule_index = {str(rule.get("ruleId")): rule for rule in rules}
    pack_thresholds = config.get("thresholds") or {}
    reject_on_high = bool(pack_thresholds.get("rejectOnHighSeverity", True))
    pack_min_agreement = float(pack_thresholds.get("minAgreement", 0.66))
    rule_pack_payload = {
        "rulePackId": snapshot.get("rulePackId"),
        "name": snapshot.get("rulePackName"),
        "version": snapshot.get("version"),
        "scope": config.get("scope"),
        "thresholds": pack_thresholds,
        "rules": rules,
    }
    model = str(snapshot.get("windowModel") or settings.wgh_rag_judge_model)
    models = settings.judge_models(model)
    temperature = settings.wgh_rag_judge_temperature
    runs = int(snapshot.get("judgeRuns") or settings.wgh_rag_judge_runs)
    runs = max(1, min(5, runs))
    prompt_version = str(snapshot.get("promptVersion") or "")

    client = WghRagClient(settings)
    run_no = 0
    failed_windows = 0
    total_in = 0
    total_out = 0
    for window in selected:
        metrics = window.metrics_json or {}
        payload = {
            "segmentId": window.id,
            "startMs": window.start_ms,
            "endMs": window.end_ms,
            "transcript": window.asr_text,
            "ocrText": window.ocr_text,
            "visualFlags": metrics.get("visualFlags") or [],
            "signals": {
                "blurVariance": metrics.get("blurVariance"),
                "brightness": metrics.get("brightness"),
                "overexposureRatio": metrics.get("overexposureRatio"),
                "underexposureRatio": metrics.get("underexposureRatio"),
                "persons": metrics.get("persons") or [],
            },
            "keyframeKey": window.keyframe_key,
            "rulePack": rule_pack_payload,
        }
        results = judge_window(
            client,
            task_id=task.id,
            model=model,
            window=payload,
            runs=runs,
            models=models,
            temperature=temperature,
        )
        for result in results:
            run_no += 1
            chat = result.chat
            if chat is not None:
                total_in += chat.tokens_in
                total_out += chat.tokens_out
            session.add(
                ModelRun(
                    id=new_id("run"),
                    task_id=task.id,
                    stage="JUDGING",
                    run_no=run_no,
                    provider="wgh",
                    model=result.model or model,
                    prompt_version=prompt_version,
                    input_hash=None,
                    output_json=(
                        result.output.model_dump()
                        if result.output is not None
                        else {"error": result.error}
                    ),
                    latency_ms=chat.latency_ms if chat else None,
                    tokens_in=chat.tokens_in if chat else 0,
                    tokens_out=chat.tokens_out if chat else 0,
                    status="SUCCESS" if result.error is None else "FAILED",
                )
            )
        if all(item.error is not None for item in results):
            failed_windows += 1
            continue
        for aggregated in aggregate_window(results, window=payload):
            finding = aggregated.finding
            kb_snippets = [
                str(item.get("content") or item.get("snippet") or "")
                for item in aggregated.sources
                if item.get("content") or item.get("snippet")
            ]
            screened = screen_finding(
                finding=finding,
                rule_index=rule_index,
                window_transcript=window.asr_text,
                window_ocr=window.ocr_text,
                kb_snippets=kb_snippets,
                raw_evidence=aggregated.evidence,
                strict=True,
            )
            if screened is None:
                continue
            decision = "REVIEW"
            if (
                finding.severity == "HIGH"
                and reject_on_high
                and aggregated.agreement is not None
                and aggregated.agreement >= pack_min_agreement
                and screened.reject_eligible
            ):
                decision = "REJECT"
            refs = [
                {**ref.model_dump(), "verification": verification}
                for ref, verification in zip(screened.refs, screened.verifications)
            ]
            evidence = dict(screened.evidence)
            evidence["verification"] = screened.evidence_status
            if screened.anchors:
                evidence["anchors"] = screened.anchors
            session.add(
                Finding(
                    id=new_id("f"),
                    task_id=task.id,
                    person_id=finding.personId,
                    category=finding.category,
                    sub_category=finding.subCategory,
                    severity=finding.severity,
                    confidence=finding.confidence,
                    agreement=aggregated.agreement,
                    start_ms=finding.startMs,
                    end_ms=finding.endMs,
                    evidence_json=evidence,
                    rule_refs_json=refs,
                    explanation=finding.explanation,
                    decision=decision,
                )
            )
            for ref, verification in zip(screened.refs, screened.verifications):
                session.add(
                    RuleCitation(
                        task_id=task.id,
                        segment_id=aggregated.segment_id,
                        model_run_id=None,
                        rule_id=ref.ruleId,
                        title=ref.title,
                        severity=ref.severity,
                        quote=ref.quote,
                        verification=verification,
                        prompt_version=prompt_version,
                    )
                )

    task.token_in += total_in
    task.token_out += total_out
    from decimal import Decimal

    task.estimated_cost = Decimal(str(task.estimated_cost or 0)) + Decimal(
        str((total_in + total_out) * 0.000002)
    )

    if failed_windows:
        raise StageError(
            "RAG_UNAVAILABLE",
            f"{failed_windows}/{len(selected)} judge windows failed all {runs} runs",
        )


def handle_aggregating(
    session: Session, task: AnalysisTask, settings: Settings, store: ObjectStore, work: Path
) -> None:
    video = _load_video(session, task)
    windows = list(
        session.scalars(select(MediaSegment).where(MediaSegment.task_id == task.id))
    )
    metrics = [window.metrics_json or {} for window in windows]
    video_meta = {
        "width": video.width,
        "height": video.height,
        "fps": float(video.fps) if video.fps is not None else None,
    }
    calibration_row = session.scalars(
        select(CalibrationRun)
        .where(
            CalibrationRun.tenant_id == task.tenant_id,
            CalibrationRun.status == "ACTIVE",
        )
        .order_by(CalibrationRun.created_at.desc())
    ).first()
    calibration = config_from_json(calibration_row.config_json) if calibration_row else None
    quality = score_from_segments(
        metrics,
        video_meta,
        calibration=calibration,
        calibration_id=calibration_row.id if calibration is not None and calibration_row else None,
    )
    if quality.overall is None:
        raise StageError("QUALITY_METRICS_MISSING", "no quality indicator could be computed")

    findings = list(session.scalars(select(Finding).where(Finding.task_id == task.id)))
    persons = list(session.scalars(select(PersonTrack).where(PersonTrack.task_id == task.id)))
    turns = list(
        session.scalars(
            select(SpeakerTurn)
            .where(SpeakerTurn.task_id == task.id)
            .order_by(SpeakerTurn.start_ms)
        )
    )
    speakers = summarize_speakers(
        [
            DiarizedSpeaker(
                speaker=item.speaker,
                start_ms=item.start_ms,
                end_ms=item.end_ms,
            )
            for item in turns
        ],
        video.duration_ms,
    )
    snapshot = task.rule_pack_snapshot or {}
    rule_count = len((snapshot.get("config") or {}).get("rules") or [])
    judge_meta = _judge_meta(
        runs=int(snapshot.get("judgeRuns") or settings.wgh_rag_judge_runs),
        models=settings.judge_models(str(snapshot.get("windowModel") or "")),
        rule_count=rule_count,
        temperature=settings.wgh_rag_judge_temperature,
    )
    payload = build_report(
        task=task,
        video=video,
        findings=findings,
        persons=persons,
        quality=quality,
        template_version=settings.report_template_version,
        speakers=speakers,
        judge_meta=judge_meta,
    )
    persist_report(
        session,
        task=task,
        payload=payload,
        template_version=settings.report_template_version,
        store=store,
    )
    from app.orchestrator.callbacks import enqueue_task_event

    enqueue_task_event(session, task)
    task.progress = 100
    task.finished_at = datetime.now(UTC)
    task.status = "COMPLETED"


HANDLERS: dict[str, Callable[[Session, AnalysisTask, Settings, ObjectStore, Path], None]] = {
    "INGESTING": handle_ingesting,
    "PREPROCESSING": handle_preprocessing,
    "TRANSCRIBING": handle_transcribing,
    "PERCEIVING": handle_perceiving,
    "RETRIEVING_RULES": handle_retrieving_rules,
    "JUDGING": handle_judging,
    "AGGREGATING": handle_aggregating,
}


def get_handler(stage: str) -> Callable[[Session, AnalysisTask, Settings, ObjectStore, Path], None]:
    handler = HANDLERS.get(stage)
    if handler is None:
        raise KeyError(f"unknown stage {stage}")
    return handler


def cleanup_workspace(task_id: str) -> None:
    shutil.rmtree(Path("var/tmp") / task_id, ignore_errors=True)
