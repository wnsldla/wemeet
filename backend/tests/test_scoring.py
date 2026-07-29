from types import SimpleNamespace

from services.scoring import calculate_score


def item(item_id, kind="do", weight=1.0, critical=False):
    return SimpleNamespace(
        id=item_id,
        guideline_type=kind,
        score_weight=weight,
        critical_flag=critical,
    )


def result(item_id, status="PASS", score=1.0, reason=None):
    return SimpleNamespace(
        guideline_item_id=item_id,
        status=status,
        score_awarded=score,
        rejection_reason_code=reason,
    )


def test_score_passes_at_or_above_80():
    items = [item(i) for i in range(1, 8)]
    results = [result(i) for i in range(1, 7)] + [result(7, "FAIL", 0, "MISSING_REQUIRED_PHRASE")]
    summary = calculate_score(items, results)
    assert summary.score > 80
    assert summary.final_verdict == "pass"


def test_score_requests_revision_between_60_and_80():
    items = [item(i) for i in range(1, 5)]
    results = [result(1), result(2), result(3), result(4, "FAIL", 0, "INSUFFICIENT_EVIDENCE")]
    summary = calculate_score(items, results)
    assert summary.score == 75
    assert summary.final_verdict == "revision_request"


def test_low_required_completion_fails():
    items = [item(i) for i in range(1, 5)]
    results = [result(1), result(2, "FAIL", 0), result(3, "FAIL", 0), result(4, "FAIL", 0)]
    assert calculate_score(items, results).final_verdict == "fail"


def test_critical_dont_failure_has_priority():
    items = [item(1), item(2, kind="dont", critical=True)]
    results = [result(1), result(2, "FAIL", 0, "OTHER_BRAND_EXPOSURE")]
    summary = calculate_score(items, results)
    assert summary.final_verdict == "fail"
    assert summary.main_rejection_reason_codes == ["OTHER_BRAND_EXPOSURE"]


def test_single_human_review_item_no_longer_gates_the_whole_video():
    # 1 of 4 required items unjudged (25%) stays under the gate, and the item is
    # dropped from the denominator instead of scoring zero.
    items = [item(i) for i in range(1, 5)]
    results = [
        result(1),
        result(2),
        result(3),
        result(4, "HUMAN_REVIEW", 0, "HUMAN_REVIEW_REQUIRED"),
    ]
    summary = calculate_score(items, results)

    assert summary.score == 100
    assert summary.final_verdict == "pass"
    assert "점수 계산에서 제외" in summary.summary_text


def test_human_review_gate_triggers_at_half_the_required_weight():
    items = [item(i) for i in range(1, 5)]
    results = [
        result(1),
        result(2),
        result(3, "HUMAN_REVIEW", 0, "HUMAN_REVIEW_REQUIRED"),
        result(4, "HUMAN_REVIEW", 0, "HUMAN_REVIEW_REQUIRED"),
    ]
    summary = calculate_score(items, results)

    assert summary.final_verdict == "human_review"
    assert "50%" in summary.summary_text


def test_human_review_items_do_not_hide_a_real_failure():
    # Judged portion is 2 items, both failing, so the verdict is still fail.
    items = [item(i) for i in range(1, 5)]
    results = [
        result(1, "FAIL", 0, "MISSING_REQUIRED_MENTION"),
        result(2, "FAIL", 0, "MISSING_REQUIRED_MENTION"),
        result(3, "HUMAN_REVIEW", 0, "HUMAN_REVIEW_REQUIRED"),
        result(4),
    ]
    summary = calculate_score(items, results)

    assert summary.final_verdict == "fail"


def test_critical_failure_still_wins_over_the_human_review_gate():
    items = [item(1), item(2, kind="dont", critical=True), item(3), item(4)]
    results = [
        result(1, "HUMAN_REVIEW", 0, "HUMAN_REVIEW_REQUIRED"),
        result(2, "FAIL", 0, "OTHER_BRAND_EXPOSURE"),
        result(3, "HUMAN_REVIEW", 0, "HUMAN_REVIEW_REQUIRED"),
        result(4, "HUMAN_REVIEW", 0, "HUMAN_REVIEW_REQUIRED"),
    ]
    assert calculate_score(items, results).final_verdict == "fail"


def test_campaign_without_required_items_needs_human_review():
    items = [item(1, kind="extra", weight=0.5)]
    results = [result(1, score=0.5)]
    assert calculate_score(items, results).final_verdict == "human_review"


def test_extra_items_add_bonus_on_top_of_judged_weight():
    items = [item(1), item(2), item(3, kind="extra", weight=0.5)]
    results = [result(1), result(2), result(3, score=0.5)]
    summary = calculate_score(items, results)

    # (2.0 required + 0.5 extra) / 2.0 judged = 125, capped at 100.
    assert summary.score == 100
    assert summary.final_verdict == "pass"
