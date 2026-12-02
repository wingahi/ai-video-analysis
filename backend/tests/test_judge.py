from app.judge.rag_judge import WindowRun, aggregate_window, parse_output
from app.judge.schema import JudgeOutput


def _content(severity: str = "HIGH", confidence: float = 0.9) -> str:
    return (
        '```json\n{"findings":[{"category":"AD_VIOLATION","severity":"%s",'
        '"confidence":%s,"startMs":0,"endMs":5000,"transcript":"最低价",'
        '"segmentRef":"seg_1","ruleRefs":[{"ruleId":"r1","quote":"不得使用绝对化用语"}],'
        '"explanation":"使用绝对化用语"}],"noFindingReason":null}\n```'
        % (severity, confidence)
    )


def test_parse_fenced_output() -> None:
    output = parse_output(_content())
    assert isinstance(output, JudgeOutput)
    assert output.findings[0].ruleRefs[0].ruleId == "r1"


def test_single_run_has_no_agreement() -> None:
    output = parse_output(_content())
    results = [WindowRun(output=output, chat=None)]
    aggregated = aggregate_window(results, window={"segmentId": "seg_1", "startMs": 0})
    assert len(aggregated) == 1
    assert aggregated[0].agreement is None


def test_three_run_majority_adopted() -> None:
    output = parse_output(_content())
    other = parse_output(_content(severity="LOW", confidence=0.6))
    results = [
        WindowRun(output=output, chat=None),
        WindowRun(output=output, chat=None),
        WindowRun(output=other, chat=None),
    ]
    aggregated = aggregate_window(results, window={"segmentId": "seg_1", "startMs": 0})
    high = [item for item in aggregated if item.finding.severity == "HIGH"]
    low = [item for item in aggregated if item.finding.severity == "LOW"]
    assert len(high) == 1
    assert high[0].agreement == 0.667
    assert low == []


def test_parse_rejects_plain_text() -> None:
    import pytest

    from app.judge.rag_judge import JudgeParseError

    with pytest.raises(JudgeParseError):
        parse_output("no violation")


def _finding_content(rule_ids: list[str], confidence: float = 0.9) -> str:
    refs = ",".join(
        '{"ruleId":"%s","quote":"社区规范：禁止发布赌博、诈骗、非法集资及协助转移资金的内容。"}'
        % rule_id
        for rule_id in rule_ids
    )
    return (
        '{"findings":[{"category":"ILLEGAL","severity":"HIGH","confidence":%s,'
        '"startMs":0,"endMs":5000,"ruleRefs":[%s],"explanation":"e"}],'
        '"noFindingReason":null}' % (confidence, refs)
    )


def test_bucket_by_rule_id_does_not_share_votes() -> None:
    a = parse_output(_finding_content(["RULE-A"]))
    b = parse_output(_finding_content(["RULE-A", "RULE-B"]))
    results = [
        WindowRun(output=a, chat=None),
        WindowRun(output=b, chat=None),
        WindowRun(output=parse_output(_finding_content(["RULE-B"])), chat=None),
    ]
    aggregated = aggregate_window(results, window={"segmentId": "seg_1", "startMs": 0})
    rules = sorted(ref.ruleId for item in aggregated for ref in item.finding.ruleRefs)
    assert rules == ["RULE-A", "RULE-B"]
    assert all(item.agreement == 0.667 for item in aggregated)


def test_rule_id_bucket_drops_minority_rule() -> None:
    results = [
        WindowRun(output=parse_output(_finding_content(["RULE-A"])), chat=None),
        WindowRun(output=parse_output(_finding_content(["RULE-A"])), chat=None),
        WindowRun(output=parse_output(_finding_content(["RULE-A", "RULE-B"])), chat=None),
    ]
    aggregated = aggregate_window(results, window={"segmentId": "seg_1", "startMs": 0})
    rules = [ref.ruleId for item in aggregated for ref in item.finding.ruleRefs]
    assert rules == ["RULE-A"]


def _rule(**overrides: object) -> dict:
    base = {
        "ruleId": "COM-ILLEGAL-01",
        "title": "赌博、诈骗与非法引流",
        "category": "ILLEGAL",
        "subCategory": "赌博诈骗",
        "severity": "HIGH",
        "match": {"anyKeywords": ["稳赚不赔", "内部渠道"]},
        "thresholds": {"minConfidence": 0.65},
        "promptGuidance": "出现赌博、刷单返利、冒充客服要求转账等内容即命中。",
        "citation": "社区规范：禁止发布赌博、诈骗、非法集资及协助转移资金的内容。",
        "positiveExamples": ["带你稳赚不赔，扫码进群领取内部渠道名额。"],
    }
    base.update(overrides)
    return base


def _out(quote: str, category: str = "ILLEGAL", severity: str = "HIGH") -> object:
    from app.judge.schema import FindingOut, JudgeOutput, RuleRefOut

    return JudgeOutput(
        findings=[
            FindingOut(
                category=category,
                subCategory="赌博诈骗" if category == "ILLEGAL" else None,
                severity=severity,
                confidence=0.92,
                startMs=0,
                endMs=1000,
                transcript="原文",
                ruleRefs=[RuleRefOut(ruleId="COM-ILLEGAL-01", quote=quote)],
                explanation="e",
            )
        ]
    )


def test_evidence_must_be_verbatim() -> None:
    from app.judge.grounding import screen_finding

    finding = _out("社区规范：禁止发布赌博、诈骗、非法集资及协助转移资金的内容。").findings[0]
    screened = screen_finding(
        finding=finding,
        rule_index={"COM-ILLEGAL-01": _rule()},
        window_transcript="兄弟們帶你穩賺不賠",
        window_ocr=None,
        kb_snippets=[],
        raw_evidence={"transcript": "模型自己改写过的台词", "tsMs": 0},
    )
    assert screened is not None
    assert screened.evidence_status["transcript"] == "DROPPED"
    assert "transcript" not in screened.evidence
    assert screened.evidence_status["ocrText"] == "ABSENT"


def test_anchor_matches_traditional_asr_keyword() -> None:
    from app.judge.grounding import screen_finding

    finding = _out("社区规范：禁止发布赌博、诈骗、非法集资及协助转移资金的内容。").findings[0]
    screened = screen_finding(
        finding=finding,
        rule_index={"COM-ILLEGAL-01": _rule()},
        window_transcript="兄弟們帶你穩賺不賠,掃馬進群領取內部渠道名額",
        window_ocr=None,
        kb_snippets=[],
        raw_evidence={},
    )
    assert screened is not None
    assert screened.reject_eligible is True
    assert screened.anchors


def test_anchor_absent_blocks_reject() -> None:
    from app.judge.grounding import screen_finding

    finding = _out("社区规范：禁止发布赌博、诈骗、非法集资及协助转移资金的内容。").findings[0]
    screened = screen_finding(
        finding=finding,
        rule_index={"COM-ILLEGAL-01": _rule()},
        window_transcript="今天聊聊网络诈骗是怎么运作的",
        window_ocr=None,
        kb_snippets=[],
        raw_evidence={},
    )
    assert screened is not None
    assert screened.reject_eligible is False


def test_category_mismatch_drops_finding() -> None:
    from app.judge.grounding import screen_finding

    finding = _out(
        "社区规范：禁止发布赌博、诈骗、非法集资及协助转移资金的内容。", category="TRAFFIC"
    ).findings[0]
    screened = screen_finding(
        finding=finding,
        rule_index={"COM-ILLEGAL-01": _rule()},
        window_transcript="带你稳赚不赔",
        window_ocr=None,
        kb_snippets=[],
        raw_evidence={},
    )
    assert screened is None


def test_kb_grounding_level() -> None:
    from app.judge.grounding import GROUNDED_IN_KB, MODEL_CITED, screen_finding

    quote = "社区规范：禁止发布赌博、诈骗、非法集资及协助转移资金的内容。"
    finding = _out(quote).findings[0]
    grounded = screen_finding(
        finding=finding,
        rule_index={"COM-ILLEGAL-01": _rule()},
        window_transcript="带你稳赚不赔",
        window_ocr=None,
        kb_snippets=["条款：社区规范：禁止发布赌博、诈骗、非法集资及协助转移资金的内容。"],
        raw_evidence={},
    )
    assert grounded is not None and grounded.verifications == [GROUNDED_IN_KB]
    ungrounded = screen_finding(
        finding=_out(quote).findings[0],
        rule_index={"COM-ILLEGAL-01": _rule()},
        window_transcript="带你稳赚不赔",
        window_ocr=None,
        kb_snippets=[],
        raw_evidence={},
    )
    assert ungrounded is not None and ungrounded.verifications == [MODEL_CITED]
