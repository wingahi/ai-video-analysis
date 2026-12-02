from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.evaluation.metrics import aggregate, match_sample, parse_violations
from app.integration.object_store import ObjectStore
from app.storage.ids import new_id
from app.storage.models import EvalDataset, EvalRun, EvalSample, Report


class EvaluationError(RuntimeError):
    pass


def render_markdown(
    dataset: EvalDataset,
    run: EvalRun,
    metrics: dict[str, Any],
    results: list[dict[str, Any]],
    errors: list[dict[str, Any]],
    iou_threshold: float,
) -> str:
    lines = [
        f"# 离线评测报告 · {dataset.name}",
        "",
        f"- 评测集：`{dataset.id}`",
        f"- 评测运行：`{run.id}`",
        f"- 样本数：{run.sample_count}，实际评测：{len(results)}",
        f"- 时间 IoU 阈值：{iou_threshold}",
        f"- 生成时间：{datetime.now(UTC).isoformat()}",
        "",
        "## 总体指标",
        "",
        "| 指标 | 数值 |",
        "|------|------|",
        f"| Precision | {metrics.get('precision')} |",
        f"| Recall | {metrics.get('recall')} |",
        f"| F1 | {metrics.get('f1')} |",
        f"| TP / FP / FN | {metrics.get('tp')} / {metrics.get('fp')} / {metrics.get('fn')} |",
        f"| 严重度一致率 | {metrics.get('severityAccuracy')} |",
        "",
        "## 分类别指标",
        "",
        "| 类别 | TP | FP | FN | Precision | Recall | F1 |",
        "|------|----|----|----|-----------|--------|----|",
    ]
    for category, bucket in sorted((metrics.get("perCategory") or {}).items()):
        lines.append(
            f"| {category} | {bucket['tp']} | {bucket['fp']} | {bucket['fn']} | "
            f"{bucket['precision']} | {bucket['recall']} | {bucket['f1']} |"
        )
    if not metrics.get("perCategory"):
        lines.append("| - | - | - | - | - | - | - |")

    lines.extend(["", "## 漏报样例", ""])
    missing = [item for result in results for item in result["missing"]][:50]
    if missing:
        lines.append("| 任务 | 类别 | 时间 | 严重度 |")
        lines.append("|------|------|------|--------|")
        for item in missing:
            lines.append(
                f"| {item['taskId']} | {item['category']} | {item['startMs']}–{item['endMs']} ms | {item['severity']} |"
            )
    else:
        lines.append("无")

    lines.extend(["", "## 误报样例", ""])
    extra = [item for result in results for item in result["extra"]][:50]
    if extra:
        lines.append("| 任务 | 类别 | 时间 | 严重度 |")
        lines.append("|------|------|------|--------|")
        for item in extra:
            lines.append(
                f"| {item['taskId']} | {item['category']} | {item['startMs']}–{item['endMs']} ms | {item['severity']} |"
            )
    else:
        lines.append("无")

    if errors:
        lines.extend(["", "## 未评测样本", ""])
        lines.append("| 任务 | 原因 |")
        lines.append("|------|------|")
        for item in errors[:50]:
            lines.append(f"| {item['taskId']} | {item['reason']} |")

    return "\n".join(lines) + "\n"


def evaluate_samples(
    session: Session, samples: list[EvalSample], iou_threshold: float = 0.3
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for sample in samples:
        report = session.scalar(select(Report).where(Report.task_id == sample.task_id))
        if report is None:
            errors.append({"taskId": sample.task_id, "reason": "report_not_found"})
            continue
        truth = parse_violations(sample.ground_truth_json)
        predicted = parse_violations((report.payload_json or {}).get("violations") or [])
        results.append(match_sample(sample.task_id, truth, predicted, iou_threshold))
    return results, errors


def create_eval_run(
    session: Session,
    *,
    dataset: EvalDataset,
    samples: list[EvalSample],
    store: ObjectStore,
    created_by: str,
    iou_threshold: float = 0.3,
) -> EvalRun:
    if not samples:
        raise EvaluationError("eval dataset has no samples")

    run = EvalRun(
        id=new_id("eval"),
        dataset_id=dataset.id,
        tenant_id=dataset.tenant_id,
        status="RUNNING",
        sample_count=len(samples),
        config_json={"iouThreshold": iou_threshold},
        created_by=created_by,
        started_at=datetime.now(UTC),
    )
    session.add(run)
    session.flush()

    results, errors = evaluate_samples(session, samples, iou_threshold)

    metrics = aggregate(results)
    metrics["errors"] = errors
    metrics["evaluatedSamples"] = len(results)
    run.metrics_json = metrics

    if not results:
        run.status = "FAILED"
        run.error_msg = "no sample had a report to evaluate"
    else:
        run.status = "COMPLETED"
        markdown = render_markdown(dataset, run, metrics, results, errors, iou_threshold)
        key = f"eval/{run.id}/report.md"
        store.put_bytes(key, markdown.encode("utf-8"), "text/markdown")
        run.report_key = key

    run.finished_at = datetime.now(UTC)
    session.flush()
    return run
