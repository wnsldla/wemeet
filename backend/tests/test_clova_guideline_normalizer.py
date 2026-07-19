import pytest

from services import clova_guideline_normalizer
from services.clova_guideline_normalizer import (
    ClovaNormalizationError,
    _build_repair_prompt,
    normalize_with_clova,
    parse_normalized_csv,
)


VALID_CSV = """item_id,source_page,guideline_type,original_clause,requirement_text,detection_method,group,pass_condition,fail_condition,critical_flag,score_weight
1,2,do,Mention the product name,Product name must be mentioned in the video,asr,required_mention,Product name is mentioned,Product name is not mentioned,false,1
2,"3,5",dont,No competitor logos,Competitor logos must not appear,vision_ai,other_brand_exposure,No competitor logo appears,A competitor logo appears,true,1
3,,extra,Bright filming is recommended,Bright filming is recommended,multimodal_ai,tone_and_mood,The video feels bright,The video does not feel bright,false,0.5
"""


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
                    "message": {"role": "assistant", "content": VALID_CSV},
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
    raw_path = tmp_path / "latest_clova_response.csv"
    repair_path = tmp_path / "latest_clova_repair_response.csv"

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "status": {"code": "20000", "message": "OK"},
                "result": {
                    "finishReason": "stop",
                    "message": {"role": "assistant", "content": f"```csv\n{VALID_CSV}```"},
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

    assert raw_path.read_text(encoding="utf-8") == VALID_CSV.strip()
    assert not repair_path.exists()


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


def test_repair_prompt_calls_out_shifted_detection_method():
    prompt = _build_repair_prompt(
        "item_id,source_page,guideline_type,original_clause,requirement_text,detection_method,group,pass_condition,fail_condition,critical_flag,score_weight\n"
        "1,8,extra,Looking for quick, addictive K-drama shortform episodes?,빠르고 중독성 있는 K-드라마 쇼트폼 에피소드를 찾고 있나요? (참고용),multimodal_ai,specific_action_or_scene,Pass,Fail,false,0.5\n",
        "지원하지 않는 detection_method입니다: 빠르고 중독성 있는 K-드라마 쇼트폼 에피소드를 찾고 있나요? (참고용)",
    )

    assert "row columns are shifted" in prompt
    assert "sample phrases into the original_clause field" in prompt
    assert "detection_method=multimodal_ai" in prompt
