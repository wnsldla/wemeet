from services.guideline_normalizer import normalize_guidelines


def test_normalizer_classifies_sample_guidelines():
    raw = """제품명을 영상 내에서 1회 이상 언급해야 한다.
영상 초반에 제품 패키지가 노출되어야 한다.
#carrotsbeauty 해시태그를 캡션에 포함해야 한다.
타 브랜드 제품이 노출되면 안 된다.
밝고 자연스러운 분위기로 제작해야 한다."""

    items = normalize_guidelines(raw)

    assert [item["item_id"] for item in items] == [
        "DO_001",
        "DO_002",
        "DO_003",
        "DONT_001",
        "DO_004",
    ]
    assert items[0]["group"] == "required_mention"
    assert items[1]["detection_method"] == "vision_ai"
    assert items[2]["group"] == "required_phrase"
    assert items[3]["critical_flag"] is True
    assert items[4]["detection_method"] == "human_review"
    assert items[4]["guideline_type"] == "do"
    assert items[4]["pass_condition"].startswith("영상에서 다음 필수 내용이 확인됨:")


def test_normalizer_uses_extra_only_with_optional_evidence():
    items = normalize_guidelines(
        "밝고 자연스러운 분위기로 제작하는 것을 권장한다."
    )

    assert items[0]["guideline_type"] == "extra"
    assert items[0]["score_weight"] == 0.5
    assert "필수 가이드 위반은 아님" in items[0]["fail_condition"]


def test_normalizer_skips_blank_lines_and_bullets():
    items = normalize_guidelines("\n- 제품명을 언급해야 한다.\n\n• 30초 이상이어야 한다.\n")
    assert len(items) == 2
    assert items[0]["item_id"] == "DO_001"
    assert items[1]["group"] == "video_length"
