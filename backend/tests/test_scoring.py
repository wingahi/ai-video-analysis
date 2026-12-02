from app.orchestrator.state_machine import can_transition
from app.report.scoring import exposure_score, grade_for, score_from_segments, sharpness_score


def test_sharpness_and_exposure() -> None:
    assert sharpness_score(20) == 0
    assert sharpness_score(100) == 100
    assert sharpness_score(60) == 50
    assert exposure_score(0, 0) == 100
    assert exposure_score(0.25, 0.25) == 0


def test_grade_thresholds() -> None:
    assert grade_for(85) == "A"
    assert grade_for(84.9) == "B"
    assert grade_for(70) == "B"
    assert grade_for(69.9) == "C"
    assert grade_for(55) == "C"
    assert grade_for(54.9) == "D"
    assert grade_for(None) is None


def test_quality_renormalizes_available_dimensions() -> None:
    result = score_from_segments(
        [
            {"blurVariance": 100, "overexposureRatio": 0.0, "underexposureRatio": 0.0},
            {"blurVariance": 100, "overexposureRatio": 0.0, "underexposureRatio": 0.0},
        ]
    )
    assert result.overall == 100
    assert result.grade == "A"
    assert set(result.dimensions) == {"visual"}
    assert result.coverage == 0.2
    assert result.confidence == 0.85


def test_quality_without_metrics() -> None:
    result = score_from_segments([{}])
    assert result.overall is None
    assert result.grade is None


def test_state_machine() -> None:
    assert can_transition("QUEUED", "INGESTING")
    assert can_transition("QUEUED", "JUDGING")
    assert can_transition("AGGREGATING", "COMPLETED")
    assert can_transition("FAILED", "QUEUED")
    assert not can_transition("COMPLETED", "QUEUED")
    assert not can_transition("PERCEIVING", "INGESTING")
