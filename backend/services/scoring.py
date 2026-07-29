from dataclasses import dataclass


# A video goes to human review only when this share of the required weight could
# not be auto-judged. Below the gate the judged portion decides the verdict.
HUMAN_REVIEW_GATE = 0.5
# Minimum share of the *judged* required weight that must pass.
REQUIRED_COMPLETION_FLOOR = 0.5
PASS_SCORE = 80.0
REVISION_SCORE = 60.0


@dataclass(frozen=True)
class ScoreSummary:
    required_max: float
    required_completion_rate: float
    score: float
    final_verdict: str
    main_rejection_reason_codes: list[str]
    summary_text: str


def calculate_score(items: list, results: list) -> ScoreSummary:
    item_by_id = {item.id: item for item in items}
    required_items = [item for item in items if item.guideline_type in {"do", "dont"}]
    required_ids = {item.id for item in required_items}
    extra_ids = {item.id for item in items if item.guideline_type == "extra"}

    required_max = sum(float(item.score_weight) for item in required_items)
    required_score = sum(
        float(result.score_awarded) for result in results if result.guideline_item_id in required_ids
    )
    extra_score = sum(
        float(result.score_awarded) for result in results if result.guideline_item_id in extra_ids
    )
    # Items the extractor could not settle are excluded from the denominator so
    # extraction limits do not read as guideline violations.
    review_weight = sum(
        float(item.score_weight)
        for result in results
        if result.status == "HUMAN_REVIEW"
        and (item := item_by_id.get(result.guideline_item_id)) is not None
        and item.guideline_type in {"do", "dont"}
    )
    judged_max = required_max - review_weight
    review_ratio = review_weight / required_max if required_max > 0 else 1.0

    completion = required_score / judged_max if judged_max > 0 else 0.0
    score = (
        min(100.0, ((required_score + extra_score) / judged_max) * 100)
        if judged_max > 0
        else 0.0
    )

    critical_failure = any(
        result.status == "FAIL"
        and (item := item_by_id.get(result.guideline_item_id)) is not None
        and item.guideline_type == "dont"
        and item.critical_flag
        for result in results
    )

    fail_reason = ""
    if critical_failure:
        verdict = "fail"
        fail_reason = "핵심 가이드 위반으로 반려되었습니다."
    elif required_max <= 0 or judged_max <= 0 or review_ratio >= HUMAN_REVIEW_GATE:
        verdict = "human_review"
    elif completion < REQUIRED_COMPLETION_FLOOR:
        verdict = "fail"
        fail_reason = "낮은 필수 이수율로 반려되었습니다."
    elif score >= PASS_SCORE:
        verdict = "pass"
    elif score >= REVISION_SCORE:
        verdict = "revision_request"
    else:
        verdict = "fail"
        fail_reason = "필수 점수가 기준에 미치지 못해 반려되었습니다."

    reason_codes = list(dict.fromkeys(
        result.rejection_reason_code
        for result in results
        if result.rejection_reason_code and result.status != "PASS"
    ))
    passed_count = sum(result.status == "PASS" for result in results)
    failed_count = sum(result.status == "FAIL" for result in results)
    review_count = sum(result.status == "HUMAN_REVIEW" for result in results)
    labels = {
        "pass": "필수 항목이 기준을 충족해 통과했습니다.",
        "revision_request": "필수 항목 일부를 보완한 뒤 다시 확인해 주세요.",
        "human_review": (
            f"필수 항목의 {round(review_ratio * 100)}%를 자동으로 판정하지 못해 "
            "사람 검수가 필요합니다."
        ),
    }
    verdict_label = fail_reason if verdict == "fail" else labels[verdict]
    summary = (
        f"{verdict_label} 통과 {passed_count}건, 실패 {failed_count}건, "
        f"사람 검수 {review_count}건입니다."
    )
    if verdict != "human_review" and review_weight > 0:
        summary += (
            f" 자동 판정이 어려운 필수 항목 {round(review_ratio * 100)}%는 "
            "점수 계산에서 제외했습니다."
        )

    return ScoreSummary(
        required_max=round(required_max, 4),
        required_completion_rate=round(completion, 4),
        score=round(score, 2),
        final_verdict=verdict,
        main_rejection_reason_codes=reason_codes,
        summary_text=summary,
    )

