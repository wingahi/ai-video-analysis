from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.storage.db import SessionLocal
from app.storage.ids import new_id
from app.storage.models import EvalDataset, EvalSample, Report
from app.training.schema import TrainConfig


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "P2-B 训练离线入口（骨架）：校验评测集、导出训练快照并写入 run manifest。"
            "本入口不执行训练、不产出模型，也不生成任何指标。"
        )
    )
    parser.add_argument("--config", required=True, help="训练配置 JSON 路径")
    parser.add_argument("--output-dir", default=None, help="覆盖配置中的 output_dir")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    config_path = Path(args.config)
    if not config_path.exists():
        print(f"config not found: {config_path}", file=sys.stderr)
        return 2
    try:
        config = TrainConfig.from_dict(json.loads(config_path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"invalid config: {exc}", file=sys.stderr)
        return 2

    with SessionLocal() as session:
        dataset = session.get(EvalDataset, config.dataset_id)
        if dataset is None:
            print(f"dataset not found: {config.dataset_id}", file=sys.stderr)
            return 2
        samples = list(
            session.scalars(
                select(EvalSample)
                .where(EvalSample.dataset_id == dataset.id)
                .order_by(EvalSample.created_at.asc())
            )
        )
        if len(samples) < 5:
            print(
                f"dataset {dataset.id} has only {len(samples)} samples; at least 5 are required",
                file=sys.stderr,
            )
            return 3

        run_id = new_id("train")
        output_dir = Path(args.output_dir or config.output_dir) / run_id
        output_dir.mkdir(parents=True, exist_ok=True)
        dataset_path = output_dir / "dataset.jsonl"

        exported = 0
        with dataset_path.open("w", encoding="utf-8") as handle:
            for sample in samples:
                report = session.scalar(
                    select(Report).where(Report.task_id == sample.task_id)
                )
                payload = report.payload_json if report else None
                handle.write(
                    json.dumps(
                        {
                            "taskId": sample.task_id,
                            "labeler": sample.labeler,
                            "split": sample.split,
                            "groundTruth": sample.ground_truth_json or {},
                            "report": {
                                "decision": (payload or {}).get("decision"),
                                "quality": (payload or {}).get("quality"),
                                "violations": (payload or {}).get("violations") or [],
                            }
                            if payload
                            else None,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                exported += 1

        manifest = {
            "runId": run_id,
            "status": "SCAFFOLD_ONLY",
            "trainingExecuted": False,
            "reason": "no training backend is configured; dataset snapshot only",
            "createdAt": datetime.now(UTC).isoformat(),
            "dataset": {
                "datasetId": dataset.id,
                "name": dataset.name,
                "sampleCount": len(samples),
                "exportedSamples": exported,
            },
            "config": {
                "backbone": config.backbone,
                "epochs": config.epochs,
                "learningRate": config.learning_rate,
                "batchSize": config.batch_size,
                "seed": config.seed,
                "notes": config.notes,
            },
            "artifacts": {"dataset": str(dataset_path)},
            "metrics": None,
        }
        manifest_path = output_dir / "run_manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"manifest written: {manifest_path}")
        print("no model or metric was produced; configure a training backend to proceed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
