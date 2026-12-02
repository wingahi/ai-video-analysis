from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TrainConfig:
    dataset_id: str
    backbone: str = "video-swin-tiny"
    epochs: int = 10
    learning_rate: float = 5e-5
    batch_size: int = 4
    seed: int = 42
    output_dir: str = "var/training"
    notes: str = ""

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "TrainConfig":
        dataset_id = str(payload.get("dataset_id") or "").strip()
        if not dataset_id:
            raise ValueError("dataset_id is required")
        epochs = int(payload.get("epochs", 10))
        if epochs <= 0:
            raise ValueError("epochs must be positive")
        learning_rate = float(payload.get("learning_rate", 5e-5))
        if learning_rate <= 0:
            raise ValueError("learning_rate must be positive")
        batch_size = int(payload.get("batch_size", 4))
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        return cls(
            dataset_id=dataset_id,
            backbone=str(payload.get("backbone") or "video-swin-tiny"),
            epochs=epochs,
            learning_rate=learning_rate,
            batch_size=batch_size,
            seed=int(payload.get("seed", 42)),
            output_dir=str(payload.get("output_dir") or "var/training"),
            notes=str(payload.get("notes") or ""),
        )
