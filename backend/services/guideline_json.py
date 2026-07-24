GUIDELINE_JSON_KEYS = [
    "item_id",
    "alternative_group_id",
    "source_page",
    "original_clause",
    "applicable_product",
    "guideline_type",
    "group",
    "requirement_text",
    "pass_condition",
    "fail_condition",
    "critical_flag",
    "detection_method",
    "score_weight",
    "need_human_check",
    "is_approved",
    "score_awarded",
    "evidence_text",
    "rejection_reason_code",
]


def to_internal_detection_method(value: str) -> str:
    normalized = value.strip().lower()
    if normalized in {"rule-based", "rule_based"}:
        return "rule_based"
    return normalized


def to_external_detection_method(value: str) -> str:
    normalized = to_internal_detection_method(value)
    if normalized == "rule_based":
        return "rule-based"
    if normalized == "human_review":
        return "multimodal_ai"
    return normalized


def guideline_item_to_json(item) -> dict:
    score_weight = float(item.score_weight)
    serialized_score = int(score_weight) if score_weight.is_integer() else score_weight
    detection_method = to_external_detection_method(item.detection_method)
    applicable_product = (
        getattr(item, "applicable_product", "UNSPECIFIED") or "UNSPECIFIED"
    )
    need_human_check = bool(getattr(item, "need_human_check", False))
    if item.detection_method == "human_review" or applicable_product == "UNSPECIFIED":
        need_human_check = True

    return {
        "item_id": item.item_id,
        "alternative_group_id": getattr(item, "alternative_group_id", "") or "",
        "source_page": item.source_page,
        "original_clause": item.original_clause,
        "applicable_product": applicable_product,
        "guideline_type": item.guideline_type,
        "group": item.group,
        "requirement_text": item.requirement_text,
        "pass_condition": item.pass_condition,
        "fail_condition": item.fail_condition,
        "critical_flag": bool(item.critical_flag),
        "detection_method": detection_method,
        "score_weight": serialized_score,
        "need_human_check": need_human_check,
        "is_approved": "",
        "score_awarded": "",
        "evidence_text": "",
        "rejection_reason_code": "",
    }


def guideline_items_to_json(items: list) -> list[dict]:
    return [guideline_item_to_json(item) for item in items]
