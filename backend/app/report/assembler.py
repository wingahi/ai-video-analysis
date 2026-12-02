from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.integration.object_store import ObjectStore
from app.report.scoring import QualityResult
from app.storage.ids import new_id
from app.storage.models import AnalysisTask, Finding, PersonTrack, Report, VideoAsset

SCHEMA_VERSION = "1.3"


def _decision(findings: list[Finding], judge_meta: dict[str, Any]) -> dict[str, Any]:
    if findings:
        risk = "HIGH" if any(item.severity == "HIGH" for item in findings) else "MEDIUM"
        max_confidence = max(float(item.confidence) for item in findings)
        agreements = [float(item.agreement) for item in findings if item.agreement is not None]
        can_reject = risk == "HIGH" and bool(agreements) and max(agreements) >= 0.66
        return {
            "result": "REJECT" if can_reject else "REVIEW",
            "riskLevel": risk,
            "confidence": round(max_confidence, 3),
            "agreement": round(max(agreements), 3) if agreements else None,
            "agreementBasis": judge_meta,
            "summary": "命中高危规则且一致性达标" if can_reject else "命中违规规则，建议人工复核",
        }
    return {
        "result": "REVIEW",
        "riskLevel": "NONE",
        "confidence": 0.0,
        "agreement": None,
        "agreementBasis": judge_meta,
        "summary": "未命中违规规则，转人工复核",
    }


def build_report(
    *,
    task: AnalysisTask,
    video: VideoAsset,
    findings: list[Finding],
    persons: list[PersonTrack],
    quality: QualityResult,
    template_version: str,
    speakers: list[dict[str, Any]] | None = None,
    judge_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    judge_meta = judge_meta or {}
    snapshot = task.rule_pack_snapshot or {}
    refs = [ref for item in findings for ref in (item.rule_refs_json or [])]
    verification_counts: dict[str, int] = {}
    for ref in refs:
        key = str(ref.get("verification") or "MODEL_CITED")
        verification_counts[key] = verification_counts.get(key, 0) + 1
    return {
        "schemaVersion": SCHEMA_VERSION,
        "taskId": task.id,
        "video": {
            "videoId": video.id,
            "durationMs": video.duration_ms,
            "width": video.width,
            "height": video.height,
            "fps": float(video.fps) if video.fps is not None else None,
            "codec": video.codec,
            "hasAudio": video.has_audio,
            "language": video.language,
        },
        "rulePack": {
            "rulePackId": task.rule_pack_id,
            "name": snapshot.get("rulePackName"),
            "version": snapshot.get("version"),
            "citationMode": snapshot.get("citationMode", "SINGLE_PASS"),
        },
        "decision": _decision(findings, judge_meta),
        "violations": [
            {
                "findingId": item.id,
                "personId": item.person_id,
                "category": item.category,
                "subCategory": item.sub_category,
                "severity": item.severity,
                "confidence": float(item.confidence),
                "agreement": float(item.agreement) if item.agreement is not None else None,
                "startMs": item.start_ms,
                "endMs": item.end_ms,
                "evidence": item.evidence_json or {},
                "ruleRefs": item.rule_refs_json or [],
                "explanation": item.explanation,
            }
            for item in findings
        ],
        "persons": [
            {
                "personId": item.person_key,
                "startMs": item.start_ms,
                "endMs": item.end_ms,
                "screenTimeMs": item.screen_time_ms,
                "screenTimeRatio": float(item.screen_time_ratio),
                "faceVisibilityRatio": float(item.face_visibility_ratio),
                "confidence": float(item.confidence),
            }
            for item in persons
        ],
        "speakers": speakers or [],
        "quality": quality.to_report(),
        "processing": {
            "profile": task.profile,
            "ruleCitations": sum(len(item.rule_refs_json or []) for item in findings),
            "citationVerification": verification_counts,
            "judgeAgreement": judge_meta,
            "tokens": {"in": task.token_in, "out": task.token_out},
            "estimatedCost": float(task.estimated_cost),
            "promptVersion": snapshot.get("promptVersion"),
            "windowModel": snapshot.get("windowModel"),
            "templateVersion": template_version,
            "scoringMode": quality.scoring_mode,
            "calibrationId": quality.calibration_id,
            "generatedAt": datetime.now(UTC).isoformat(),
        },
        "disclaimer": "AI 结论仅作为辅助依据，最终处置由人工或业务系统决定。",
    }


def persist_report(
    session: Session,
    *,
    task: AnalysisTask,
    payload: dict[str, Any],
    template_version: str,
    store: ObjectStore,
) -> Report:
    key = f"reports/{task.id}.json"
    body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    store.put_bytes(key, body, "application/json")
    report = Report(
        id=new_id("rep"),
        task_id=task.id,
        schema_version=SCHEMA_VERSION,
        template_version=template_version,
        payload_json=payload,
        summary=payload["decision"]["summary"],
    )
    session.add(report)
    return report
