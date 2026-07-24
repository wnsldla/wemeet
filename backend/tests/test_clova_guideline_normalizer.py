import json

import pytest

from services import clova_guideline_normalizer
from services.clova_guideline_normalizer import (
    ClovaNormalizationError,
    _build_repair_prompt,
    normalize_with_clova,
    parse_normalized_csv,
    parse_normalized_json,
    salvage_normalized_json,
)


VALID_CSV = """item_id,source_page,guideline_type,original_clause,requirement_text,detection_method,group,pass_condition,fail_condition,critical_flag,score_weight
1,2,do,Mention the product name,Product name must be mentioned in the video,asr,required_mention,Product name is mentioned,Product name is not mentioned,false,1
2,"3,5",dont,No competitor logos,Competitor logos must not appear,vision_ai,other_brand_exposure,No competitor logo appears,A competitor logo appears,true,1
3,,extra,Bright filming is recommended,Bright filming is recommended,multimodal_ai,tone_and_mood,The video feels bright,The video does not feel bright,false,0.5
"""
VALID_JSON_ITEMS = [
    {
        "item_id": "ITEM_001",
        "alternative_group_id": "",
        "source_page": "2",
        "original_clause": "The video must be at least 30 seconds long.",
        "applicable_product": "ALL",
        "guideline_type": "do",
        "group": "video_length",
        "requirement_text": "영상 길이는 30초 이상이어야 한다.",
        "pass_condition": "영상의 전체 재생 시간이 30초 이상이다.",
        "fail_condition": "영상의 전체 재생 시간이 30초 미만이다.",
        "critical_flag": False,
        "detection_method": "rule-based",
        "score_weight": 1,
        "need_human_check": False,
        "is_approved": "",
        "score_awarded": "",
        "evidence_text": "",
        "rejection_reason_code": "",
    },
    {
        "item_id": "ITEM_002",
        "alternative_group_id": "",
        "source_page": "3",
        "original_clause": "Do not show competitor logos.",
        "applicable_product": "product1",
        "guideline_type": "dont",
        "group": "other_brand_exposure",
        "requirement_text": "경쟁사 로고를 노출하지 않는다.",
        "pass_condition": "영상 전체에서 경쟁사 로고가 확인되지 않는다.",
        "fail_condition": "영상에서 경쟁사 로고가 한 번 이상 확인된다.",
        "critical_flag": True,
        "detection_method": "vision_ai",
        "score_weight": 1,
        "need_human_check": True,
        "is_approved": "",
        "score_awarded": "",
        "evidence_text": "",
        "rejection_reason_code": "",
    },
    {
        "item_id": "ITEM_003",
        "alternative_group_id": "ALT_001",
        "source_page": "5",
        "original_clause": "Keeping the mood bright and natural is recommended.",
        "applicable_product": "UNSPECIFIED",
        "guideline_type": "extra",
        "group": "tone_and_mood",
        "requirement_text": "밝고 자연스러운 분위기를 유지하는 것을 권장한다.",
        "pass_condition": "영상에서 밝고 자연스러운 분위기가 일관되게 느껴진다.",
        "fail_condition": "밝고 자연스러운 분위기가 확인되지 않지만 필수 가이드 위반은 아니다.",
        "critical_flag": False,
        "detection_method": "multimodal_ai",
        "score_weight": 0.5,
        "need_human_check": True,
        "is_approved": "",
        "score_awarded": "",
        "evidence_text": "",
        "rejection_reason_code": "",
    },
]
VALID_JSON = json.dumps(VALID_JSON_ITEMS, ensure_ascii=False)


def test_parse_normalized_json_maps_prompt_schema_to_internal_fields():
    items = parse_normalized_json(VALID_JSON)

    assert [item["item_id"] for item in items] == ["ITEM_001", "ITEM_002", "ITEM_003"]
    assert items[0]["detection_method"] == "rule_based"
    assert items[1]["applicable_product"] == "product1"
    assert items[2]["alternative_group_id"] == "ALT_001"
    assert items[2]["need_human_check"] is True
    assert items[0]["pass_condition"] == "영상의 전체 재생 시간이 30초 이상이다."
    assert items[0]["fail_condition"] == "영상의 전체 재생 시간이 30초 미만이다."


def test_parse_normalized_json_rejects_missing_required_key():
    invalid_items = json.loads(VALID_JSON)
    del invalid_items[0]["applicable_product"]

    with pytest.raises(ClovaNormalizationError, match="applicable_product"):
        parse_normalized_json(json.dumps(invalid_items, ensure_ascii=False))


def test_parse_normalized_json_rejects_direct_instruction_misclassified_as_extra():
    invalid_items = json.loads(VALID_JSON)
    invalid_items[2]["original_clause"] = "Keep the mood bright and natural."

    with pytest.raises(ClovaNormalizationError, match="guideline_type=do"):
        parse_normalized_json(json.dumps(invalid_items, ensure_ascii=False))


def test_parse_normalized_json_rejects_generic_pass_fail_conditions():
    invalid_items = json.loads(VALID_JSON)
    invalid_items[0]["pass_condition"] = (
        f"요구사항 충족: {invalid_items[0]['requirement_text']}"
    )
    invalid_items[0]["fail_condition"] = (
        f"요구사항 미충족: {invalid_items[0]['requirement_text']}"
    )

    with pytest.raises(ClovaNormalizationError, match="실제 판정 기준"):
        parse_normalized_json(json.dumps(invalid_items, ensure_ascii=False))


def test_parse_normalized_json_accepts_legacy_vision_ai_pair():
    items = json.loads(VALID_JSON)

    parsed = parse_normalized_json(json.dumps(items, ensure_ascii=False))

    assert parsed[1]["detection_method"] == "vision_ai"
    assert parsed[1]["group"] == "other_brand_exposure"


def test_parse_normalized_json_accepts_metadata_required_phrase_pair():
    item = json.loads(VALID_JSON)[0]
    item.update(
        {
            "original_clause": "Include #brand in the post caption.",
            "group": "required_phrase",
            "requirement_text": "게시물 캡션에 #brand를 포함해야 한다.",
            "pass_condition": "게시물 캡션에서 #brand가 확인된다.",
            "fail_condition": "게시물 캡션에 #brand가 없다.",
            "detection_method": "rule-based",
        }
    )

    parsed = parse_normalized_json(json.dumps([item], ensure_ascii=False))

    assert parsed[0]["detection_method"] == "rule_based"
    assert parsed[0]["group"] == "required_phrase"


def test_parse_normalized_json_rejects_invalid_method_group_pair():
    items = json.loads(VALID_JSON)
    items[0]["detection_method"] = "ocr"

    with pytest.raises(ClovaNormalizationError, match="조합"):
        parse_normalized_json(json.dumps(items, ensure_ascii=False))


def test_salvage_normalized_json_keeps_all_items_and_repairs_only_bad_pairs():
    items = json.loads(VALID_JSON)
    items[0]["detection_method"] = "ocr"
    items[2]["detection_method"] = "vision_ai"
    original_conditions = [
        (item["pass_condition"], item["fail_condition"])
        for item in items
    ]

    salvaged = salvage_normalized_json(json.dumps(items, ensure_ascii=False))

    assert len(salvaged) == 3
    assert [item["item_id"] for item in salvaged] == [
        "ITEM_001",
        "ITEM_002",
        "ITEM_003",
    ]
    assert salvaged[0]["detection_method"] == "rule_based"
    assert salvaged[0]["group"] == "video_length"
    assert salvaged[2]["detection_method"] == "multimodal_ai"
    assert salvaged[2]["group"] == "tone_and_mood"
    assert salvaged[0]["need_human_check"] is True
    assert [
        (item["pass_condition"], item["fail_condition"])
        for item in salvaged
    ] == original_conditions


def test_salvage_normalized_json_keeps_unrepairable_item_editable():
    items = json.loads(VALID_JSON)
    del items[1]["pass_condition"]

    salvaged = salvage_normalized_json(json.dumps(items, ensure_ascii=False))

    assert len(salvaged) == 3
    assert salvaged[1]["item_id"] == "ITEM_002"
    assert salvaged[1]["original_clause"] == items[1]["original_clause"]
    assert salvaged[1]["need_human_check"] is True
    assert salvaged[1]["pass_condition"].startswith("사람이 다음 요구사항")


def test_parse_normalized_csv_maps_prompt_values_to_internal_values():
    items = parse_normalized_csv(VALID_CSV)

    assert [item["item_id"] for item in items] == ["1", "2", "3"]
    assert [item["guideline_type"] for item in items] == ["do", "dont", "extra"]
    assert items[0]["detection_method"] == "asr"
    assert items[1]["critical_flag"] is True
    assert items[2]["score_weight"] == 0.5


def test_parse_normalized_csv_keeps_legacy_prompt_values_compatible():
    legacy_csv = VALID_CSV.replace(",do,", ",do's,", 1).replace(",dont,", ",don'ts,", 1)

    items = parse_normalized_csv(legacy_csv)

    assert [item["guideline_type"] for item in items] == ["do", "dont", "extra"]


def test_parse_normalized_csv_accepts_prompt_method_values_and_human_review():
    csv_content = """item_id,source_page,guideline_type,original_clause,requirement_text,detection_method,group,pass_condition,fail_condition,critical_flag,score_weight
1,1,do,Must Hashtags,Required hashtags must be included,rule_based,required_phrase,Required hashtags are included,Required hashtags are missing,false,1
2,2,extra,Conflicting page counts,Operator must confirm the final standard,human_review,specific_action_or_scene,Operator confirms the final standard,Final standard is not confirmed,false,0.5
"""

    items = parse_normalized_csv(csv_content)

    assert items[0]["detection_method"] == "rule_based"
    assert items[1]["detection_method"] == "human_review"


def test_parse_normalized_csv_rejects_group_method_mismatch():
    invalid = VALID_CSV.replace("asr,required_mention", "asr,video_length", 1)

    with pytest.raises(ClovaNormalizationError):
        parse_normalized_csv(invalid)


def test_parse_normalized_csv_repairs_unquoted_commas_in_text_fields():
    csv_content = """item_id,source_page,guideline_type,original_clause,requirement_text,detection_method,group,pass_condition,fail_condition,critical_flag,score_weight
1,8,extra,Looking for quick, addictive K-drama shortform episodes?; 3 K-drama shorts you can watch anytime, anywhere.,빠르고 중독성 있는 K-드라마 쇼트폼을 소개하는 오프닝 훅 문구를 참고하거나 변형하여 사용할 수 있음,multimodal_ai,specific_action_or_scene,영상 시작부에 관심 유도형 오프닝 훅이 사용됨,관련 오프닝 훅이 사용되지 않았으나 필수 위반은 아님,false,0.5
"""

    items = parse_normalized_csv(csv_content)

    assert len(items) == 1
    assert items[0]["guideline_type"] == "extra"
    assert items[0]["detection_method"] == "multimodal_ai"
    assert items[0]["group"] == "specific_action_or_scene"
    assert "quick, addictive" in items[0]["original_clause"]


def test_parse_normalized_csv_repairs_shifted_detection_method_column():
    csv_content = """item_id,source_page,guideline_type,original_clause,requirement_text,detection_method,group,pass_condition,fail_condition,critical_flag,score_weight
1,8,extra,Looking for quick, addictive K-drama shortform episodes?,빠르고 중독성 있는 K-드라마 쇼트폼 에피소드를 찾고 있나요? (참고용),빠르고 중독성 있는 K-드라마 쇼트폼을 소개하는 오프닝 훅 문구를 참고하거나 변형하여 사용할 수 있음,multimodal_ai,specific_action_or_scene,영상 시작부에 관심 유도형 오프닝 훅이 사용됨,관련 오프닝 훅이 사용되지 않았으나 필수 위반은 아님,false,0.5
"""

    items = parse_normalized_csv(csv_content)

    assert items[0]["detection_method"] == "multimodal_ai"
    assert items[0]["requirement_text"].startswith("빠르고 중독성 있는")
    assert "(참고용)" in items[0]["original_clause"]


def test_parse_normalized_csv_merges_split_sample_hook_extra_rows():
    csv_content = """item_id,source_page,guideline_type,original_clause,requirement_text,detection_method,group,pass_condition,fail_condition,critical_flag,score_weight
1,8,extra,"Looking for quick, addictive K-drama shortform episodes?","빠르고 중독성 있는 K-드라마 쇼트폼 에피소드를 찾고 있나요?",multimodal_ai,specific_action_or_scene,"오프닝 훅으로 제공된 문구 중 하나를 사용하거나 변형하여 포함함","제공된 오프닝 훅 문구가 사용되거나 변형되어 포함되지 않았으나 필수 위반은 아님",false,0.5
2,8,extra,"3 K-drama shorts you can watch anytime, anywhere.","언제 어디서나 시청할 수 있는 3개의 K-드라마 쇼트",multimodal_ai,specific_action_or_scene,"오프닝 훅으로 제공된 문구 중 하나를 사용하거나 변형하여 포함함","제공된 오프닝 훅 문구가 사용되거나 변형되어 포함되지 않았으나 필수 위반은 아님",false,0.5
3,8,extra,"If you love fast, bingeable K-drama moments, these are for you.","빠르고 몰아치는 K-드라마 순간들을 좋아한다면 이것이 당신을 위한 것",multimodal_ai,specific_action_or_scene,"오프닝 훅으로 제공된 문구 중 하나를 사용하거나 변형하여 포함함","제공된 오프닝 훅 문구가 사용되거나 변형되어 포함되지 않았으나 필수 위반은 아님",false,0.5
4,8,do,"Mention SOONSHOT","SOONSHOT을 언급해야 함",asr,required_mention,"SOONSHOT이 언급됨","SOONSHOT이 언급되지 않음",false,1
"""

    items = parse_normalized_csv(csv_content)

    assert len(items) == 2
    assert items[0]["item_id"] == "1"
    assert items[0]["guideline_type"] == "extra"
    assert items[0]["requirement_text"] == "빠르고 중독성 있는 K-드라마 쇼트폼을 소개하는 오프닝 훅 문구를 참고하거나 변형하여 사용할 수 있음"
    assert items[0]["score_weight"] == 0.5
    assert "anytime, anywhere" in items[0]["original_clause"]
    assert items[1]["item_id"] == "2"
    assert items[1]["guideline_type"] == "do"


def test_parse_normalized_csv_merges_split_sample_hook_extra_rows_with_phrase_specific_conditions():
    csv_content = """item_id,source_page,guideline_type,original_clause,requirement_text,detection_method,group,pass_condition,fail_condition,critical_flag,score_weight
1,8,extra,"Looking for quick, addictive K-drama shortform episodes?","빠르고 중독성 있는 K-드라마 쇼트폼을 찾는 오프닝 훅 문구를 참고하거나 변형하여 사용할 수 있음",multimodal_ai,specific_action_or_scene,"오프닝 훅으로 '빠르고 중독성 있는 K-드라마 쇼트폼을 찾고 있나요?'와 같은 문구가 사용되거나 변형되어 사용됨","해당 오프닝 훅 문구가 사용되지 않았으나 필수 위반은 아님",false,0.5
2,8,extra,"3 K-drama shorts you can watch anytime, anywhere.","언제 어디서나 시청 가능한 3개의 K-드라마 쇼트 정보를 제공하는 오프닝 훅 문구를 참고하거나 변형하여 사용할 수 있음",multimodal_ai,specific_action_or_scene,"오프닝 훅으로 '언제 어디서나 시청 가능한 3개의 K-드라마 쇼트'와 같은 문구가 사용되거나 변형되어 사용됨","해당 오프닝 훅 문구가 사용되지 않았으나 필수 위반은 아님",false,0.5
3,8,extra,"If you love fast, bingeable K-drama moments, these are for you.","빠르고 연속적으로 시청 가능한 K-드라마 순간들을 좋아한다면 이를 위한 콘텐츠임을 알리는 오프닝 훅 문구를 참고하거나 변형하여 사용할 수 있음",multimodal_ai,specific_action_or_scene,"오프닝 훅으로 '빠르고 연속적으로 시청 가능한 K-드라마 순간들을 좋아한다면 이를 위한 콘텐츠임'과 같은 문구가 사용되거나 변형되어 사용됨","해당 오프닝 훅 문구가 사용되지 않았으나 필수 위반은 아님",false,0.5
4,8,do,"Mention SOONSHOT","SOONSHOT을 언급해야 함",asr,required_mention,"SOONSHOT이 언급됨","SOONSHOT이 언급되지 않음",false,1
"""

    items = parse_normalized_csv(csv_content)

    assert len(items) == 2
    assert items[0]["guideline_type"] == "extra"
    assert items[0]["requirement_text"] == "빠르고 중독성 있는 K-드라마 쇼트폼을 소개하는 오프닝 훅 문구를 참고하거나 변형하여 사용할 수 있음"
    assert items[0]["pass_condition"] == "영상 시작부에 제시된 예시와 유사한 목적의 관심 유도형 오프닝 훅이 사용됨"
    assert items[0]["score_weight"] == 0.5
    assert "bingeable" in items[0]["original_clause"]
    assert items[1]["item_id"] == "2"


def test_parse_normalized_csv_repairs_missing_method_and_group():
    csv_content = """item_id,source_page,guideline_type,original_clause,requirement_text,detection_method,group,pass_condition,fail_condition,critical_flag,score_weight
1,8,do's,"Keep the tone light, natural, and reaction-based (e.g., vibes, acting style, pacing).","톤을 가볍고 자연스럽고 반응 기반으로 유지해야 함 (예: 분위기, 연기 스타일, 속도)","영상의 톤이 가볍고 자연스러우며 반응 기반임","영상의 톤이 무겁거나 부자연스럽거나 반응 기반이 아님",false,1
"""

    items = parse_normalized_csv(csv_content)

    assert items[0]["detection_method"] == "multimodal_ai"
    assert items[0]["group"] == "tone_and_mood"
    assert items[0]["pass_condition"] == "영상의 톤이 가볍고 자연스러우며 반응 기반임"


def test_parse_normalized_csv_repairs_invalid_method_group_pair_when_group_is_clear():
    csv_content = """item_id,source_page,guideline_type,original_clause,requirement_text,detection_method,group,pass_condition,fail_condition,critical_flag,score_weight
1,8,do's,"Use the provided assets only (no extra footage needed).","제공된 자산만 사용하고 추가적인 영상 소스를 사용하지 말아야 함",multimodal_ai,other_brand_exposure,"제공된 자산만 사용되고 추가적인 외부 영상 소스가 포함되지 않음","제공된 자산이 아닌 외부 영상 소스가 포함됨",false,1
"""

    items = parse_normalized_csv(csv_content)

    assert items[0]["detection_method"] == "vision_ai"
    assert items[0]["group"] == "other_brand_exposure"


def test_parse_normalized_csv_repairs_video_track_group_for_app_mention_timing():
    csv_content = """item_id,source_page,guideline_type,original_clause,requirement_text,detection_method,group,pass_condition,fail_condition,critical_flag,score_weight
1,8,do's,"Keep the app mention near the end of the video, not at the beginning","앱 언급을 비디오의 시작 부분이 아닌 끝 부분에 배치해야 함","rule-based","video_track","앱 언급이 비디오의 끝 부분에 위치","앱 언급이 비디오의 시작 부분에 위치",false,1
"""

    items = parse_normalized_csv(csv_content)

    assert items[0]["detection_method"] == "multimodal_ai"
    assert items[0]["group"] == "specific_action_or_scene"


def test_parse_normalized_csv_repairs_must_tag_and_hashtag_rows():
    csv_content = """item_id,source_page,guideline_type,original_clause,requirement_text,detection_method,group,pass_condition,fail_condition,critical_flag,score_weight
1,8,extra,"Must Tag: TikTok → @soonshot_id Instagram → @soonshot.official / @soonshot_id","필수 태그: TikTok → @soonshot_id Instagram → @soonshot.official / @soonshot_id","ocr","required_phrase","TikTok에는 @soonshot_id, Instagram에는 @soonshot.official / @soonshot_id로 태그됨","지정된 태그가 누락됨",false,0.5
2,8,extra,"Must Hashtags: #soonshot #kshortdrama #kdrama","필수 해시태그: #soonshot #kshortdrama #kdrama","ocr","required_phrase","#soonshot, #kshortdrama, #kdrama 해시태그가 모두 포함됨","필수 해시태그 중 하나라도 누락됨",false,0.5
"""

    items = parse_normalized_csv(csv_content)

    assert [item["guideline_type"] for item in items] == ["do", "do"]
    assert [item["detection_method"] for item in items] == ["rule_based", "rule_based"]
    assert [item["group"] for item in items] == ["required_phrase", "required_phrase"]
    assert [item["score_weight"] for item in items] == [1.0, 1.0]


def test_parse_normalized_csv_repairs_physical_line_breaks_inside_row():
    csv_content = """item_id,source_page,guideline_type,original_clause,requirement_text,detection_method,group,pass_condition,fail_condition,critical_flag,score_weight
1,8,extra,Looking for quick, addictive K-drama shortform episodes?
3 K-drama shorts you can watch anytime, anywhere.
If you love fast, bingeable K-drama moments, these are for you.,빠르고 중독성 있는 K-드라마 쇼트폼을 소개하는 오프닝 훅 문구를 참고하거나 변형하여 사용할 수 있음,multimodal_ai,specific_action_or_scene,영상 시작부에 관심 유도형 오프닝 훅이 사용됨,관련 오프닝 훅이 사용되지 않았으나 필수 위반은 아님,false,0.5
2,9,do,Mention SOONSHOT,SOONSHOT을 언급해야 함,asr,required_mention,SOONSHOT이 언급됨,SOONSHOT이 언급되지 않음,false,1
"""

    items = parse_normalized_csv(csv_content)

    assert len(items) == 2
    assert items[0]["detection_method"] == "multimodal_ai"
    assert "anytime, anywhere" in items[0]["original_clause"]
    assert items[1]["item_id"] == "2"


def test_normalize_with_clova_uses_v3_bearer_api(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "status": {"code": "20000", "message": "OK"},
                "result": {
                    "finishReason": "stop",
                    "message": {"role": "assistant", "content": VALID_JSON},
                },
            }

    class FakeClient:
        def __init__(self, timeout):
            captured["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def post(self, url, headers, json):
            captured.update(url=url, headers=headers, json=json)
            return FakeResponse()

    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setenv("CLOVA_STUDIO_MODEL", "HCX-007")
    monkeypatch.setattr(clova_guideline_normalizer.httpx, "Client", FakeClient)

    items = normalize_with_clova("The product name must be mentioned.", "guide.docx")

    assert len(items) == 3
    assert captured["url"].endswith("/v3/chat-completions/HCX-007")
    assert captured["headers"]["Authorization"] == "Bearer nv-test-key"
    assert captured["json"]["thinking"] == {"effort": "none"}


def test_normalize_with_clova_writes_latest_raw_response(monkeypatch, tmp_path):
    raw_path = tmp_path / "latest_clova_response.json"
    repair_path = tmp_path / "latest_clova_repair_response.json"

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "status": {"code": "20000", "message": "OK"},
                "result": {
                    "finishReason": "stop",
                    "message": {"role": "assistant", "content": f"```json\n{VALID_JSON}\n```"},
                },
            }

    class FakeClient:
        def __init__(self, timeout):
            self.timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def post(self, url, headers, json):
            return FakeResponse()

    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setattr(clova_guideline_normalizer, "RAW_CLOVA_RESPONSE_PATH", raw_path)
    monkeypatch.setattr(clova_guideline_normalizer, "REPAIRED_CLOVA_RESPONSE_PATH", repair_path)
    monkeypatch.setattr(clova_guideline_normalizer.httpx, "Client", FakeClient)

    normalize_with_clova("The product name must be mentioned.", "guide.docx")

    assert json.loads(raw_path.read_text(encoding="utf-8")) == VALID_JSON_ITEMS
    assert not repair_path.exists()


def test_normalize_with_clova_salvages_items_when_repair_still_fails(monkeypatch):
    invalid_items = json.loads(VALID_JSON)
    invalid_items[0]["detection_method"] = "ocr"
    invalid_json = json.dumps(invalid_items, ensure_ascii=False)
    calls = []

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "status": {"code": "20000", "message": "OK"},
                "result": {
                    "finishReason": "stop",
                    "message": {"role": "assistant", "content": invalid_json},
                },
            }

    class FakeClient:
        def __init__(self, timeout):
            self.timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def post(self, url, headers, json):
            calls.append(json)
            return FakeResponse()

    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setattr(clova_guideline_normalizer.httpx, "Client", FakeClient)

    items = normalize_with_clova("The product name must be mentioned.", "guide.docx")

    assert len(calls) == 2
    assert len(items) == len(VALID_JSON_ITEMS)
    assert items[0]["detection_method"] == "rule_based"
    assert items[0]["need_human_check"] is True
    assert items[1]["original_clause"] == VALID_JSON_ITEMS[1]["original_clause"]


def test_normalize_with_clova_salvages_raw_items_when_repair_request_fails(monkeypatch):
    invalid_items = json.loads(VALID_JSON)
    invalid_items[0]["detection_method"] = "ocr"
    invalid_json = json.dumps(invalid_items, ensure_ascii=False)
    calls = []

    def fake_request(_base_url, _model, _api_key, _request_body):
        calls.append(True)
        if len(calls) == 1:
            return invalid_json
        raise ClovaNormalizationError("repair request failed", 502)

    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setattr(
        clova_guideline_normalizer,
        "_request_clova_content",
        fake_request,
    )

    items = normalize_with_clova("The product name must be mentioned.", "guide.docx")

    assert len(calls) == 2
    assert len(items) == len(VALID_JSON_ITEMS)
    assert items[0]["detection_method"] == "rule_based"
    assert items[1]["original_clause"] == VALID_JSON_ITEMS[1]["original_clause"]


def test_normalize_with_clova_repairs_simple_split_csv_locally(monkeypatch):
    malformed_csv = """item_id,source_page,guideline_type,original_clause,requirement_text,detection_method,group,pass_condition,fail_condition,critical_flag,score_weight
1,1,do,Original clause has, a comma,Requirement text,asr,required_mention,Pass,Fail,false,1
"""
    calls = []

    class FakeResponse:
        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "status": {"code": "20000", "message": "OK"},
                "result": {
                    "finishReason": "stop",
                    "message": {"role": "assistant", "content": self.content},
                },
            }

    class FakeClient:
        def __init__(self, timeout):
            self.timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def post(self, url, headers, json):
            calls.append(json)
            return FakeResponse(malformed_csv if len(calls) == 1 else VALID_CSV)

    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setattr(clova_guideline_normalizer.httpx, "Client", FakeClient)

    items = normalize_with_clova("The product name must be mentioned.", "guide.docx")

    assert len(items) == 1
    assert len(calls) == 1
    assert items[0]["original_clause"] == "Original clause has, a comma"
    assert items[0]["detection_method"] == "asr"


def test_repair_prompt_requires_the_json_schema():
    prompt = _build_repair_prompt(
        '{"item_id": "ITEM_001"}',
        "applicable_product가 누락되었습니다.",
    )

    assert "one JSON array" in prompt
    assert "exactly these 18 keys" in prompt
    assert "alternative_group_id" in prompt
    assert "vision_ai" in prompt


def test_normalization_prompt_keeps_legacy_coverage_rules_with_json_output():
    prompt = clova_guideline_normalizer.PROMPT_PATH.read_text(encoding="utf-8")

    assert "Return exactly one valid JSON array and nothing else." in prompt
    assert "Every object must contain exactly these keys in this exact order:" in prompt
    assert "Step 10: Perform a coverage audit" in prompt
    assert "Post caption, hashtag, and account-tag requirements use rule-based + required_phrase." in prompt
    assert "vision_ai + required_object_exposure" in prompt
    assert "HARD EXCLUSION GATE" not in prompt
    assert "need_human_check" in prompt
    assert "pass_condition" in prompt
    assert "fail_condition" in prompt
