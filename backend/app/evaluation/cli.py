from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import select

from app.evaluation.metrics import aggregate
from app.evaluation.service import create_eval_run, evaluate_samples, render_markdown
from app.integration.object_store import get_object_store
from app.storage.db import SessionLocal
from app.storage.models import EvalDataset, EvalRun, EvalSample


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="离线评测：对比评测集人工标注与已完成任务的报告结论，输出 Markdown 指标报告。"
    )
    parser.add_argument("--dataset-id", required=True, help="评测集 ID")
    parser.add_argument(
        "--output",
        default="var/eval-report.md",
        help="Markdown 输出路径（默认 var/eval-report.md）",
    )
    parser.add_argument("--iou", type=float, default=0.3, help="时间 IoU 匹配阈值")
    parser.add_argument(
        "--persist",
        action="store_true",
        help="同时写入 eval_run 并把报告上传对象存储",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    with SessionLocal() as session:
        dataset = session.get(EvalDataset, args.dataset_id)
        if dataset is None:
            print(f"dataset not found: {args.dataset_id}", file=sys.stderr)
            return 2
        samples = list(
            session.scalars(
                select(EvalSample)
                .where(EvalSample.dataset_id == dataset.id)
                .order_by(EvalSample.created_at.asc())
            )
        )
        if not samples:
            print("dataset has no samples", file=sys.stderr)
            return 2

        results, errors = evaluate_samples(session, samples, args.iou)
        if not results:
            print("no sample had a report to evaluate", file=sys.stderr)
            return 3

        metrics = aggregate(results)
        metrics["errors"] = errors
        metrics["evaluatedSamples"] = len(results)
        preview = EvalRun(
            id="local_preview",
            dataset_id=dataset.id,
            tenant_id=dataset.tenant_id,
            status="COMPLETED",
            sample_count=len(samples),
            metrics_json=metrics,
            config_json={"iouThreshold": args.iou},
        )
        markdown = render_markdown(dataset, preview, metrics, results, errors, args.iou)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(markdown, encoding="utf-8")
        print(json.dumps(metrics, ensure_ascii=False, indent=2))
        print(f"report written: {output}")

        if args.persist:
            run = create_eval_run(
                session,
                dataset=dataset,
                samples=samples,
                store=get_object_store(),
                created_by="cli",
                iou_threshold=args.iou,
            )
            session.commit()
            print(f"eval run persisted: {run.id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
