"""由 scripts/calibrate_judge.py 基于反例集回归生成，勿手改。

MIN_CONFIDENCE_OVERRIDES 为空表示沿用 rule_catalog 中手填的默认阈值。
EVALUATION 记录生成时的样本与误判率，便于追溯阈值来源。
"""

MIN_CONFIDENCE_OVERRIDES: dict[str, float] = {
    "COM-ILLEGAL-01": 0.7,
    "COM-AD-01": 0.6,
    "COM-PRIVACY-01": 0.6,
    "COM-TRAFFIC-01": 0.6,
    "COM-MEDICAL-01": 0.65,
    "COM-MINOR-01": 0.65,
    "COM-HATE-01": 0.7
}

EVALUATION: dict[str, object] = {
    "generatedAt": "2026-12-01T13:33:21.070829+00:00",
    "cases": 16,
    "positives": 6,
    "negatives": 10,
    "runs": 3,
    "models": [
        "wgh-window-44",
        "wgh-window-47"
    ],
    "before": {
        "label": "before",
        "cases": 10,
        "misjudged": 0,
        "misjudgeRate": 0.0,
        "autoRejects": 0
    },
    "after": {
        "label": "after",
        "cases": 10,
        "misjudged": 0,
        "misjudgeRate": 0.0,
        "autoRejects": 0
    },
    "positiveHit": {
        "before": 4,
        "after": 4
    },
    "overrides": {
        "COM-ILLEGAL-01": 0.7,
        "COM-AD-01": 0.6,
        "COM-PRIVACY-01": 0.6,
        "COM-TRAFFIC-01": 0.6,
        "COM-MEDICAL-01": 0.65,
        "COM-MINOR-01": 0.65,
        "COM-HATE-01": 0.7
    },
    "skipped": {}
}
