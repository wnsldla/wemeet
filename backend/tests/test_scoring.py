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


def test_score_passes_at_or_above_85():
    items = [item(i) for i in range(1, 8)]
    results = [result(i) for i in range(1, 7)] + [result(7, "FAIL", 0, "MISSING_REQUIRED_PHRASE")]
    summary = calculate_score(items, results)
    assert summary.score > 85
    assert summary.final_verdict == "pass"


def test_score_requests_revision_between_70_and_85():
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


def test_required_human_review_has_priority_over_score():
    items = [item(1), item(2)]
    results = [result(1), result(2, "HUMAN_REVIEW", 0, "HUMAN_REVIEW_REQUIRED")]
    assert calculate_score(items, results).final_verdict == "human_review"

