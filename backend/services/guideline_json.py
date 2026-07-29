GUIDELINE_JSON_KEYS = [
    "item_id",
    "source_page",
    "original_clause",
    "applicable_product",
    "guideline_type",
    "group",
    "requirement_text",
    "pass_condition",
    "fail_condition",
    "critical_flag",
    "score_weight",
    "is_approved",
    "score_awarded",
    "evidence_text",
    "rejection_reason_code",
]


def guideline_item_to_json(item) -> dict:
    score_weight = float(item.score_weight)
    serialized_score = int(score_weight) if score_weight.is_integer() else score_weight
    applicable_product = (
        getattr(item, "applicable_product", "UNSPECIFIED") or "UNSPECIFIED"
    )

    return {
        "item_id": item.item_id,
        "source_page": item.source_page,
        "original_clause": item.original_clause,
        "applicable_product": applicable_product,
        "guideline_type": item.guideline_type,
        "group": item.group,
        "requirement_text": item.requirement_text,
        "pass_condition": item.pass_condition,
        "fail_condition": item.fail_condition,
        "critical_flag": bool(item.critical_flag),
        "score_weight": serialized_score,
        "is_approved": "",
        "score_awarded": "",
        "evidence_text": "",
        "rejection_reason_code": "",
    }


def guideline_items_to_json(items: list) -> list[dict]:
    return [guideline_item_to_json(item) for item in items]
