from types import SimpleNamespace

from services.evaluator import evaluate_item


def make_item(**overrides):
    values = {
        "requirement_text": "제품명을 영상 내에서 1회 이상 언급해야 한다.",
        "group": "required_mention",
        "detection_method": "asr",
        "score_weight": 1.0,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def make_video(**overrides):
    values = {
        "duration_seconds": 34,
        "caption_text": "오늘 사용한 후기 #carrotsbeauty",
        "transcript_text": "오늘은 이 선크림을 사용했습니다.",
        "ocr_text": "촉촉한 데일리 선크림",
        "detected_objects_text": "선크림, 제품 패키지",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


campaign = SimpleNamespace(product_name="선크림")


def test_required_mention_passes_when_product_is_in_transcript():
    result = evaluate_item(make_item(), make_video(), campaign)
    assert result.status == "PASS"
    assert result.score_awarded == 1.0


def test_required_mention_requires_review_when_transcript_is_empty():
    result = evaluate_item(make_item(), make_video(transcript_text=""), campaign)
    assert result.status == "HUMAN_REVIEW"
    assert result.rejection_reason_code == "HUMAN_REVIEW_REQUIRED"


def test_required_ocr_requires_review_when_ocr_evidence_is_empty():
    item = make_item(detection_method="ocr")

    result = evaluate_item(item, make_video(ocr_text=""), campaign)

    assert result.status == "HUMAN_REVIEW"
    assert result.rejection_reason_code == "HUMAN_REVIEW_REQUIRED"


def test_required_vision_requires_review_when_visual_evidence_is_empty():
    item = make_item(detection_method="vision_ai")

    result = evaluate_item(item, make_video(detected_objects_text=""), campaign)

    assert result.status == "HUMAN_REVIEW"
    assert result.rejection_reason_code == "HUMAN_REVIEW_REQUIRED"


def test_other_brand_is_a_critical_item_failure_signal():
    item = make_item(
        requirement_text="타 브랜드 제품이 노출되면 안 된다.",
        group="other_brand_exposure",
        detection_method="vision_ai",
    )
    result = evaluate_item(item, make_video(detected_objects_text="선크림, other_brand"), campaign)
    assert result.status == "FAIL"
    assert result.rejection_reason_code == "OTHER_BRAND_EXPOSURE"


def test_other_brand_requires_review_when_visual_evidence_is_empty():
    item = make_item(
        requirement_text="Other brands must not appear.",
        group="other_brand_exposure",
        detection_method="vision_ai",
    )

    result = evaluate_item(item, make_video(detected_objects_text=""), campaign)

    assert result.status == "HUMAN_REVIEW"
    assert result.rejection_reason_code == "HUMAN_REVIEW_REQUIRED"


def test_prohibited_expression_requires_review_when_all_text_evidence_is_empty():
    item = make_item(
        requirement_text='Do not use the phrase "guaranteed".',
        group="prohibited_expression",
        detection_method="ocr",
    )
    video = make_video(caption_text="", transcript_text="", ocr_text="")

    result = evaluate_item(item, video, campaign)

    assert result.status == "HUMAN_REVIEW"
    assert result.rejection_reason_code == "HUMAN_REVIEW_REQUIRED"


def test_tone_and_mood_requires_human_review():
    item = make_item(
        requirement_text="밝고 자연스러운 분위기로 제작해야 한다.",
        group="tone_and_mood",
        detection_method="human_review",
    )
    result = evaluate_item(item, make_video(), campaign)
    assert result.status == "HUMAN_REVIEW"
    assert result.needs_human_review is True


def test_video_length_uses_numeric_constraint():
    item = make_item(
        requirement_text="영상 길이는 30초 이상이어야 한다.",
        group="video_length",
        detection_method="rule_based",
    )
    assert evaluate_item(item, make_video(duration_seconds=34), campaign).status == "PASS"
    assert evaluate_item(item, make_video(duration_seconds=20), campaign).status == "FAIL"
