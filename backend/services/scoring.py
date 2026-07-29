from dataclasses import dataclass


PASS_CUTOFF = 70.0
REVISION_CUTOFF = 60.0
HUMAN_REVIEW_GATE_RATIO = 0.5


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
    result_by_item_id = {result.guideline_item_id: result for result in results}
    required_items = [item for item in items if item.guideline_type in {"do", "dont"}]

    required_total = sum(float(item.score_weight) for item in required_items)
    review_required = sum(
        float(item.score_weight)
        for item in required_items
        if (result := result_by_item_id.get(item.id)) is not None
        and result.status == "HUMAN_REVIEW"
    )
    review_ratio = review_required / required_total if required_total > 0 else 0.0

    scorable_required_ids = {
        item.id
        for item in required_items
        if (result := result_by_item_id.get(item.id)) is None
        or result.status != "HUMAN_REVIEW"
    }
    extra_ids = {
        item.id
        for item in items
        if item.guideline_type == "extra"
        and (
            (result := result_by_item_id.get(item.id)) is None
            or result.status != "HUMAN_REVIEW"
        )
    }

    required_max = sum(
        float(item.score_weight)
        for item in required_items
        if item.id in scorable_required_ids
    )
    required_score = sum(
        float(result.score_awarded)
        for result in results
        if result.guideline_item_id in scorable_required_ids
    )
    extra_score = sum(
        float(result.score_awarded)
        for result in results
        if result.guideline_item_id in extra_ids
    )
    completion = required_score / required_max if required_max > 0 else 0.0
    score = (
        min(100.0, ((required_score + extra_score) / required_max) * 100)
        if required_max > 0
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
        fail_reason = "치명 가이드 위반으로 반려되었습니다."
    elif review_ratio >= HUMAN_REVIEW_GATE_RATIO and review_required > 0:
        verdict = "human_review"
    elif score >= PASS_CUTOFF:
        verdict = "pass"
    elif score >= REVISION_CUTOFF:
        verdict = "revision_request"
    else:
        verdict = "fail"
        fail_reason = "최종 점수가 기준에 미치지 못해 반려되었습니다."

    reason_codes = list(
        dict.fromkeys(
            result.rejection_reason_code
            for result in results
            if result.rejection_reason_code and result.status != "PASS"
        )
    )
    passed_count = sum(result.status == "PASS" for result in results)
    failed_count = sum(result.status == "FAIL" for result in results)
    review_count = sum(result.status == "HUMAN_REVIEW" for result in results)
    labels = {
        "pass": "자동 판정 기준을 충족해 통과했습니다.",
        "revision_request": "일부 항목을 보완한 뒤 다시 확인해 주세요.",
        "human_review": "자동 판정이 어려운 항목 비율이 높아 사람 검수가 필요합니다.",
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
