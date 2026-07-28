from dataclasses import dataclass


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
    completion = required_score / required_max if required_max > 0 else 0.0
    score = min(100.0, ((required_score + extra_score) / required_max) * 100) if required_max > 0 else 0.0

    critical_failure = any(
        result.status == "FAIL"
        and (item := item_by_id.get(result.guideline_item_id)) is not None
        and item.guideline_type == "dont"
        and item.critical_flag
        for result in results
    )
    required_review = any(
        result.status == "HUMAN_REVIEW" and result.guideline_item_id in required_ids
        for result in results
    )

    fail_reason = ""
    if critical_failure:
        verdict = "fail"
        fail_reason = "핵심 가이드 위반으로 반려되었습니다."
    elif required_review:
        verdict = "human_review"
    elif completion < 0.6:
        verdict = "fail"
        fail_reason = "낮은 필수 이수율로 반려되었습니다."
    elif score >= 85:
        verdict = "pass"
    elif score >= 70:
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
        "human_review": "필수 항목 중 자동 판정이 어려운 내용이 있어 사람 검수가 필요합니다.",
    }
    verdict_label = fail_reason if verdict == "fail" else labels[verdict]
    summary = (
        f"{verdict_label} 통과 {passed_count}건, 실패 {failed_count}건, "
        f"사람 검수 {review_count}건입니다."
    )

    return ScoreSummary(
        required_max=round(required_max, 4),
        required_completion_rate=round(completion, 4),
        score=round(score, 2),
        final_verdict=verdict,
        main_rejection_reason_codes=reason_codes,
        summary_text=summary,
    )

