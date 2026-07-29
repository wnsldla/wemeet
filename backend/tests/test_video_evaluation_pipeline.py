import json
from types import SimpleNamespace

import httpx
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
    creator_native_language="스페인어",
    official_event_name="Noryangjin Global Seafood Festival 2026",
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
    assert '"creator_native_language": "스페인어"' in messages[1]["content"]
    assert '"official_event_name": "Noryangjin Global Seafood Festival 2026"' in messages[1]["content"]


def test_build_messages_passes_visual_timeline_as_json_object():
    timeline = {
        "analysis_status": "partial",
        "frames": [
            {
                "frame_index": 1,
                "timestamp_seconds": 2.5,
                "scene": "제품을 손에 든 장면",
            }
        ],
        "batch_errors": [{"batch_index": 2, "error": "request failed"}],
    }
    video = make_video(
        detected_objects_text=(
            "운영자 보충 메모\n\n"
            f"{video_evaluation_pipeline.AUTO_FRAME_ANALYSIS_MARKER}\n"
            f"{json.dumps(timeline, ensure_ascii=False)}"
        )
    )

    messages = build_evaluation_messages(
        [make_item()],
        video,
        campaign,
        "평가 프롬프트",
    )
    content = messages[1]["content"]

    assert '"detected_objects_text": "운영자 보충 메모"' in content
    assert '"visual_timeline": {' in content
    assert '"analysis_status": "partial"' in content
    assert '"timestamp_seconds": 2.5' in content


def _video_with_timeline(frames: list[dict]):
    return make_video(
        detected_objects_text=(
            f"{video_evaluation_pipeline.AUTO_FRAME_ANALYSIS_MARKER}\n"
            f"{json.dumps({'analysis_status': 'success', 'frames': frames}, ensure_ascii=False)}"
        )
    )


def _outcome(
    status: str,
    evidence_text: str,
    reason: str | None = "HUMAN_REVIEW_REQUIRED",
):
    return video_evaluation_pipeline.EvaluationOutcome(
        status=status,
        is_approved=status == "PASS",
        score_awarded=1.0 if status == "PASS" else 0.0,
        evidence_text=evidence_text,
        rejection_reason_code=None if status == "PASS" else reason,
        needs_human_review=status == "HUMAN_REVIEW",
        confidence=0.75,
    )


def test_evidence_guard_passes_voiceover_or_subtitle_when_subtitle_is_confirmed():
    item = make_item(
        "ITEM_003",
        group="audio_track",
        original_clause="Use voiceover or subtitles to explain the visit.",
        requirement_text="음성 또는 자막으로 방문 맥락을 설명해야 함",
        pass_condition="음성 또는 자막 중 하나로 방문 맥락이 설명됨",
        fail_condition="음성과 자막 모두에서 설명이 확인되지 않음",
        score_weight=1.5,
    )
    video = _video_with_timeline(
        [
            {
                "frame_index": 3,
                "timestamp_seconds": 2.4,
                "visible_text": ["Hoy visitamos el mercado", "Today we visit the market"],
                "scene": "시장 방문을 소개하는 자막",
                "analysis_status": "success",
            }
        ]
    )

    guarded = video_evaluation_pipeline.apply_evidence_consistency_guards(
        [item],
        [_outcome("HUMAN_REVIEW", "자막이 포함되어 있으나 음성 해설의 유무는 명확하지 않습니다.")],
        video,
    )

    assert guarded[0].status == "PASS"
    assert guarded[0].score_awarded == 1.5
    assert guarded[0].rejection_reason_code is None
    assert "00:02" in guarded[0].evidence_text
    assert "음성 또는 자막 중 하나" in guarded[0].evidence_text


def test_evidence_guard_does_not_relax_true_voiceover_and_subtitle_requirement():
    item = make_item(
        "ITEM_AND",
        group="audio_track",
        original_clause="Use voiceover and subtitles.",
        requirement_text="음성과 자막을 모두 제공해야 함",
        pass_condition="음성과 자막이 모두 확인됨",
        fail_condition="둘 중 하나라도 누락됨",
    )
    video = _video_with_timeline(
        [{"timestamp_seconds": 1, "visible_text": ["subtitle"], "scene": "자막"}]
    )

    guarded = video_evaluation_pipeline.apply_evidence_consistency_guards(
        [item],
        [_outcome("HUMAN_REVIEW", "자막은 확인되지만 음성은 확인할 수 없음")],
        video,
    )

    assert guarded[0].status == "HUMAN_REVIEW"


def test_evidence_guard_passes_timestamped_external_entrance_scene():
    item = make_item(
        "ITEM_002",
        group="specific_action_or_scene",
        original_clause="Show the exterior entrance of Noryangjin Fish Market.",
        requirement_text="노량진수산시장 외부 입구를 보여줘야 함",
        pass_condition="시장 외부 입구와 건물 간판이 확인됨",
        fail_condition="외부 입구 장면이 없음",
        score_weight=2.0,
    )
    video = _video_with_timeline(
        [
            {
                "frame_index": 2,
                "timestamp_seconds": 1.367,
                "visible_text": ["노량진수산시장"],
                "objects": ["market building", "sign"],
                "scene": "Outdoors in front of the Noryangjin Fish Market building",
                "analysis_status": "success",
            }
        ]
    )

    guarded = video_evaluation_pipeline.apply_evidence_consistency_guards(
        [item],
        [_outcome("HUMAN_REVIEW", "외부 입구인지 추가 확인 필요")],
        video,
    )

    assert guarded[0].status == "PASS"
    assert guarded[0].score_awarded == 2.0
    assert "00:01" in guarded[0].evidence_text


def test_evidence_guard_corrects_face_blur_failure_code():
    item = make_item(
        "ITEM_005",
        guideline_type="dont",
        group="video_filter",
        original_clause="Blur all third-party faces.",
        requirement_text="일반인 얼굴은 블러 또는 모자이크 처리해야 함",
        pass_condition="모든 일반인 얼굴이 가려짐",
        fail_condition="가려지지 않은 일반인 얼굴이 노출됨",
    )

    guarded = video_evaluation_pipeline.apply_evidence_consistency_guards(
        [item],
        [_outcome("FAIL", "00:10에 블러 처리되지 않은 일반인 얼굴이 보임", "MISSING_REQUIRED_OBJECT_EXPOSURE")],
        make_video(),
    )

    assert guarded[0].status == "FAIL"
    assert guarded[0].rejection_reason_code == "PORTRAIT_RIGHTS_ISSUE"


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


def test_salvage_rejects_empty_items_array():
    outcomes = video_evaluation_pipeline._salvage_evaluation_responses(
        ['{"items": []}'],
        [make_item("1")],
    )

    assert outcomes is None


def test_salvage_rejects_response_when_all_items_are_malformed():
    content = json.dumps(
        {
            "items": [
                {
                    "item_id": "1",
                    "status": "UNKNOWN",
                    "evidence_text": "",
                    "confidence": "invalid",
                }
            ]
        }
    )

    outcomes = video_evaluation_pipeline._salvage_evaluation_responses(
        [content],
        [make_item("1")],
    )

    assert outcomes is None


def test_partial_salvage_accepts_legacy_csv_response():
    content = (
        "item_id,is_approved,evidence_text,rejection_reason_code\n"
        "1,TRUE,제품명을 확인해 요구사항을 충족함,MISSING_REQUIRED_PHRASE\n"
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


def test_source_result_wins_over_conflicting_repair_result():
    original_content = (
        "item_id,is_approved,score_awarded,evidence_text,rejection_reason_code\n"
        "1,TRUE,1,장면이 요구사항을 충족하는 것으로 해석됨,MISSING_REQUIRED_PHRASE\n"
    )
    repaired_content = json.dumps(
        {
            "items": [
                {
                    "item_id": "1",
                    "status": "FAIL",
                    "evidence_text": "장면이 요구사항을 충족하는 것으로 해석됨",
                    "rejection_reason_code": "MISSING_REQUIRED_PHRASE",
                    "confidence": 1,
                }
            ]
        },
        ensure_ascii=False,
    )

    outcomes = video_evaluation_pipeline._salvage_evaluation_responses(
        [original_content, repaired_content],
        [make_item("1")],
    )

    assert outcomes is not None
    assert outcomes[0].status == "PASS"
    assert outcomes[0].score_awarded == 1.0
    assert outcomes[0].rejection_reason_code is None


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
    monkeypatch.setenv("VIDEO_EVALUATION_MODEL", "HCX-007")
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
    assert captured["request_body"]["responseFormat"]["type"] == "json"
    assert "thinking" not in captured["request_body"]
    assert (tmp_path / "raw.json").exists()


def test_clova_provider_fails_when_original_and_repair_have_no_valid_items(
    monkeypatch,
    tmp_path,
):
    calls = []

    def fake_request(_base_url, _model, _api_key, request_body):
        calls.append(request_body)
        return '{"items": []}'

    monkeypatch.setenv("VIDEO_EVALUATION_PROVIDER", "clova")
    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setenv("VIDEO_EVALUATION_MODEL", "HCX-007")
    monkeypatch.setattr(video_evaluation_pipeline, "_request_clova_content", fake_request)
    monkeypatch.setattr(
        video_evaluation_pipeline,
        "RAW_EVALUATION_RESPONSE_PATH",
        tmp_path / "raw.json",
    )
    monkeypatch.setattr(
        video_evaluation_pipeline,
        "REPAIRED_EVALUATION_RESPONSE_PATH",
        tmp_path / "repair.json",
    )

    with pytest.raises(VideoEvaluationError):
        run_video_evaluation([make_item()], make_video(), campaign)

    assert len(calls) == 2


def test_debug_response_write_failure_does_not_fail_evaluation(monkeypatch, tmp_path):
    def fail_write_text(*_args, **_kwargs):
        raise PermissionError("read-only debug directory")

    monkeypatch.setattr(type(tmp_path), "write_text", fail_write_text)

    video_evaluation_pipeline._write_debug_response(
        tmp_path / "response.json",
        '{"items": []}',
    )


def test_clova_provider_keeps_valid_legacy_csv_decision_without_remote_repair(
    monkeypatch,
    tmp_path,
):
    original_content = (
        "item_id,is_approved,score_awarded,evidence_text,rejection_reason_code\n"
        "1,TRUE,1,장면이 요구사항을 충족하는 것으로 해석됨,MISSING_REQUIRED_PHRASE\n"
    )
    calls = []

    def fake_request(_base_url, _model, _api_key, request_body):
        calls.append(request_body)
        return original_content

    monkeypatch.setenv("VIDEO_EVALUATION_PROVIDER", "clova")
    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setenv("VIDEO_EVALUATION_MODEL", "HCX-007")
    monkeypatch.setattr(video_evaluation_pipeline, "_request_clova_content", fake_request)
    monkeypatch.setattr(
        video_evaluation_pipeline,
        "RAW_EVALUATION_RESPONSE_PATH",
        tmp_path / "raw.csv",
    )
    monkeypatch.setattr(
        video_evaluation_pipeline,
        "REPAIRED_EVALUATION_RESPONSE_PATH",
        tmp_path / "repair.json",
    )

    results = run_video_evaluation([make_item()], make_video(), campaign)

    assert len(calls) == 1
    assert results[0][1].status == "PASS"
    assert results[0][1].score_awarded == 1.0
    assert results[0][1].rejection_reason_code is None
    assert not (tmp_path / "repair.json").exists()


def test_clova_request_retries_without_unsupported_structured_output(monkeypatch):
    request = httpx.Request(
        "POST",
        "https://clovastudio.stream.ntruss.com/v3/chat-completions/HCX-007",
    )
    responses = [
        httpx.Response(
            400,
            request=request,
            json={
                "status": {
                    "code": "40001",
                    "message": (
                        "Invalid parameter: thinking, responseFormat. "
                        "Please refer to API documentation"
                    ),
                }
            },
        ),
        httpx.Response(
            200,
            request=request,
            json={
                "status": {"code": "20000"},
                "result": {
                    "finishReason": "stop",
                    "message": {
                        "content": '{"items": []}',
                    },
                },
            },
        ),
    ]
    sent_bodies = []

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, _exc_type, _exc, _traceback):
            return False

        def post(self, _url, headers, json):
            assert headers["Authorization"] == "Bearer nv-test-key"
            sent_bodies.append(json)
            return responses.pop(0)

    monkeypatch.setattr(
        video_evaluation_pipeline.httpx,
        "Client",
        lambda timeout: FakeClient(),
    )
    request_body = video_evaluation_pipeline._build_evaluation_request_body(
        [{"role": "user", "content": "평가"}],
        "HCX-007",
        100,
    )

    content = video_evaluation_pipeline._request_clova_content(
        "https://clovastudio.stream.ntruss.com",
        "HCX-007",
        "nv-test-key",
        request_body,
    )

    assert content == '{"items": []}'
    assert len(sent_bodies) == 2
    assert "responseFormat" in sent_bodies[0]
    assert "thinking" not in sent_bodies[0]
    assert "responseFormat" not in sent_bodies[1]
    assert "thinking" not in sent_bodies[1]
    assert request_body["responseFormat"]["type"] == "json"


def test_clova_request_retries_on_rate_limit(monkeypatch):
    request = httpx.Request(
        "POST",
        "https://clovastudio.stream.ntruss.com/v3/chat-completions/HCX-007",
    )
    responses = [
        httpx.Response(
            429,
            request=request,
            headers={"Retry-After": "0"},
            json={
                "status": {
                    "code": "42901",
                    "message": "Too many requests: rate exceeded.",
                }
            },
        ),
        httpx.Response(
            429,
            request=request,
            json={"status": {"code": "42901", "message": "Too many requests."}},
        ),
        httpx.Response(
            200,
            request=request,
            json={
                "status": {"code": "20000"},
                "result": {
                    "finishReason": "stop",
                    "message": {"content": '{"items": []}'},
                },
            },
        ),
    ]

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, _exc_type, _exc, _traceback):
            return False

        def post(self, _url, headers, json):
            return responses.pop(0)

    sleeps: list[float] = []
    monkeypatch.setattr(video_evaluation_pipeline.time, "sleep", sleeps.append)
    monkeypatch.setattr(
        video_evaluation_pipeline.httpx,
        "Client",
        lambda timeout: FakeClient(),
    )
    monkeypatch.setenv("CLOVA_RATE_LIMIT_BASE_DELAY", "1")

    content = video_evaluation_pipeline._request_clova_content(
        "https://clovastudio.stream.ntruss.com",
        "HCX-007",
        "nv-test-key",
        {"messages": []},
    )

    assert content == '{"items": []}'
    assert len(sleeps) == 2
    # First retry honors the Retry-After: 0 header.
    assert sleeps[0] == 0.0


def test_clova_request_raises_after_exhausting_rate_limit_retries(monkeypatch):
    request = httpx.Request(
        "POST",
        "https://clovastudio.stream.ntruss.com/v3/chat-completions/HCX-007",
    )

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, _exc_type, _exc, _traceback):
            return False

        def post(self, _url, headers, json):
            return httpx.Response(
                429,
                request=request,
                headers={"Retry-After": "0"},
                json={"status": {"code": "42901", "message": "rate exceeded"}},
            )

    monkeypatch.setattr(video_evaluation_pipeline.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(
        video_evaluation_pipeline.httpx,
        "Client",
        lambda timeout: FakeClient(),
    )
    monkeypatch.setenv("CLOVA_RATE_LIMIT_MAX_RETRIES", "3")

    with pytest.raises(VideoEvaluationError) as exc_info:
        video_evaluation_pipeline._request_clova_content(
            "https://clovastudio.stream.ntruss.com",
            "HCX-007",
            "nv-test-key",
            {"messages": []},
        )
    assert "429" in exc_info.value.detail


def test_clova_request_preserves_content_when_finish_reason_is_length(
    monkeypatch,
):
    request = httpx.Request(
        "POST",
        "https://clovastudio.stream.ntruss.com/v3/chat-completions/HCX-007",
    )
    partial_content = (
        '{"items":[{"item_id":"ITEM_001","status":"PASS",'
        '"evidence_text":"확인됨","rejection_reason_code":null,'
        '"confidence":0.9}'
    )

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, _exc_type, _exc, _traceback):
            return False

        def post(self, _url, headers, json):
            return httpx.Response(
                200,
                request=request,
                json={
                    "status": {"code": "20000"},
                    "result": {
                        "finishReason": "length",
                        "message": {"content": partial_content},
                    },
                },
            )

    monkeypatch.setattr(
        video_evaluation_pipeline.httpx,
        "Client",
        lambda timeout: FakeClient(),
    )

    assert video_evaluation_pipeline._request_clova_content(
        "https://clovastudio.stream.ntruss.com",
        "HCX-007",
        "nv-test-key",
        {"messages": []},
    ) == partial_content


def test_video_evaluation_prompt_requests_json_only():
    prompt = video_evaluation_pipeline.PROMPT_PATH.read_text(encoding="utf-8")

    assert "Return exactly one JSON object" in prompt
    assert '"items": [' in prompt
    assert "Return CSV only" not in prompt
