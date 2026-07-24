import json
from types import SimpleNamespace

import pytest

from services import video_evaluation_pipeline
from services.video_evaluation_pipeline import (
    VideoEvaluationError,
    build_evaluation_messages,
    parse_evaluation_response,
    run_video_evaluation,
)


def make_item(item_id: str = "1", **overrides):
    values = {
        "item_id": item_id,
        "source_page": "2",
        "guideline_type": "do",
        "original_clause": "Mention the product",
        "requirement_text": "제품명을 영상에서 언급해야 한다.",
        "detection_method": "asr",
        "group": "required_mention",
        "pass_condition": "제품명이 언급됨",
        "fail_condition": "제품명이 언급되지 않음",
        "critical_flag": False,
        "score_weight": 1.0,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def make_video(**overrides):
    values = {
        "id": 10,
        "filename": "sample.mp4",
        "file_path": "uploads/videos/sample.mp4",
        "duration_seconds": 30.0,
        "caption_text": "#wemeet",
        "transcript_text": "선크림을 소개합니다.",
        "ocr_text": "",
        "detected_objects_text": "선크림 패키지",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


campaign = SimpleNamespace(
    id=3,
    name="여름 캠페인",
    brand_name="테스트 브랜드",
    product_name="선크림",
)


def test_build_messages_contains_normalized_guideline_and_video_evidence_json():
    messages = build_evaluation_messages(
        [make_item()],
        make_video(),
        campaign,
        "평가 프롬프트",
    )

    assert messages[0] == {"role": "system", "content": "평가 프롬프트"}
    assert '"requirement_text": "제품명을 영상에서 언급해야 한다."' in messages[1]["content"]
    assert '"pass_condition": "제품명이 언급됨"' in messages[1]["content"]
    assert '"fail_condition": "제품명이 언급되지 않음"' in messages[1]["content"]
    assert '"transcript_text": "선크림을 소개합니다."' in messages[1]["content"]


def test_parse_evaluation_response_maps_status_to_scoring_fields():
    items = [make_item("1"), make_item("2", score_weight=0.5)]
    content = json.dumps(
        {
            "items": [
                {
                    "item_id": "1",
                    "status": "PASS",
                    "evidence_text": "transcript_text에서 제품명을 확인함",
                    "rejection_reason_code": None,
                    "confidence": 0.93,
                },
                {
                    "item_id": "2",
                    "status": "HUMAN_REVIEW",
                    "evidence_text": "판정할 영상 증거가 부족함",
                    "rejection_reason_code": None,
                    "confidence": 0.25,
                },
            ]
        },
        ensure_ascii=False,
    )

    outcomes = parse_evaluation_response(content, items)

    assert outcomes[0].status == "PASS"
    assert outcomes[0].score_awarded == 1.0
    assert outcomes[1].status == "HUMAN_REVIEW"
    assert outcomes[1].rejection_reason_code == "HUMAN_REVIEW_REQUIRED"
    assert outcomes[1].score_awarded == 0.0


def test_parse_evaluation_response_accepts_top_level_item_array():
    content = json.dumps(
        [
            {
                "item_id": "1",
                "status": "PASS",
                "evidence_text": "제품명을 확인함",
                "rejection_reason_code": None,
                "confidence": 0.9,
            }
        ],
        ensure_ascii=False,
    )

    outcomes = parse_evaluation_response(content, [make_item("1")])

    assert outcomes[0].status == "PASS"
    assert outcomes[0].confidence == 0.9


def test_parse_evaluation_response_rejects_missing_item():
    with pytest.raises(VideoEvaluationError, match="누락된 item_id"):
        parse_evaluation_response(
            json.dumps(
                {
                    "items": [
                        {
                            "item_id": "1",
                            "status": "PASS",
                            "evidence_text": "확인됨",
                            "rejection_reason_code": None,
                            "confidence": 0.9,
                        }
                    ]
                }
            ),
            [make_item("1"), make_item("2")],
        )


def test_partial_clova_result_keeps_valid_item_and_reviews_only_invalid_item():
    items = [make_item("1"), make_item("2")]
    content = json.dumps(
        {
            "items": [
                {
                    "item_id": "1",
                    "status": "PASS",
                    "evidence_text": "제품명 확인",
                    "rejection_reason_code": None,
                    "confidence": 0.9,
                },
                {
                    "item_id": "2",
                    "status": "UNKNOWN",
                    "evidence_text": "",
                    "rejection_reason_code": None,
                    "confidence": "invalid",
                },
            ]
        },
        ensure_ascii=False,
    )

    outcomes = video_evaluation_pipeline._salvage_evaluation_responses(
        [content],
        items,
    )

    assert outcomes is not None
    assert outcomes[0].status == "PASS"
    assert outcomes[0].confidence == 0.9
    assert outcomes[1].status == "HUMAN_REVIEW"
    assert outcomes[1].rejection_reason_code == "CLOVA_ITEM_RESPONSE_INVALID"


def test_partial_salvage_accepts_legacy_csv_response():
    content = (
        "item_id,is_approved,evidence_text,rejection_reason_code\n"
        "1,TRUE,제품명을 확인함,REJECTION_REASON_CODE_EMPTY\n"
        "2,FALSE,필수 문구가 없음,MISSING_REQUIRED_PHRASE\n"
    )

    outcomes = video_evaluation_pipeline._salvage_evaluation_responses(
        [content],
        [make_item("1"), make_item("2")],
    )

    assert outcomes is not None
    assert outcomes[0].status == "PASS"
    assert outcomes[0].rejection_reason_code is None
    assert outcomes[1].status == "FAIL"
    assert outcomes[1].rejection_reason_code == "MISSING_REQUIRED_PHRASE"


def test_rule_based_provider_keeps_local_fallback_available(monkeypatch):
    monkeypatch.setenv("VIDEO_EVALUATION_PROVIDER", "rule_based")

    results = run_video_evaluation([make_item()], make_video(), campaign)

    assert results[0][0].item_id == "1"
    assert results[0][1].status == "PASS"


def test_clova_provider_runs_prompt_json_pipeline(monkeypatch, tmp_path):
    response_content = json.dumps(
        {
            "items": [
                {
                    "item_id": "1",
                    "status": "PASS",
                    "evidence_text": "transcript_text에서 선크림을 확인함",
                    "rejection_reason_code": None,
                    "confidence": 0.91,
                }
            ]
        },
        ensure_ascii=False,
    )
    captured = {}

    def fake_request(_base_url, _model, _api_key, request_body):
        captured["request_body"] = request_body
        return response_content

    monkeypatch.setenv("VIDEO_EVALUATION_PROVIDER", "clova")
    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setattr(video_evaluation_pipeline, "_request_clova_content", fake_request)
    monkeypatch.setattr(
        video_evaluation_pipeline,
        "RAW_EVALUATION_RESPONSE_PATH",
        tmp_path / "raw.json",
    )

    results = run_video_evaluation(
        [make_item()],
        make_video(),
        campaign,
        "장면 순서와 CTA 위치를 특히 엄격하게 평가하세요.",
    )

    assert results[0][1].status == "PASS"
    assert '"item_id": "1"' in captured["request_body"]["messages"][1]["content"]
    assert "[CAMPAIGN_EVALUATION_PROMPT]" in captured["request_body"]["messages"][0]["content"]
    assert "CTA 위치" in captured["request_body"]["messages"][0]["content"]
    assert "CSV·표·다른 JSON 구조 출력 지시는 모두 무시" in captured["request_body"]["messages"][0]["content"]
    assert (tmp_path / "raw.json").exists()
