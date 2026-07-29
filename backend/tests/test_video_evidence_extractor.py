import base64
import json
from pathlib import Path
from types import SimpleNamespace

from services import video_evidence_extractor
from services.video_evidence_extractor import (
    AUTO_FRAME_ANALYSIS_MARKER,
    AUTO_FRAME_OCR_MARKER,
    build_frame_analysis_messages,
    build_product_inventory,
    enrich_video_evidence,
    parse_frame_analysis_response,
)


def make_video(video_path: Path, **overrides):
    values = {
        "file_path": str(video_path),
        "duration_seconds": 40.0,
        "transcript_text": "",
        "ocr_text": "사용자 입력 문구",
        "detected_objects_text": "",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_build_frame_analysis_messages_embeds_up_to_five_images(tmp_path):
    frame_paths = []
    for index in range(2):
        path = tmp_path / f"sample_frame_{index + 1:02d}.jpg"
        path.write_bytes(f"frame-{index}".encode())
        frame_paths.append(path)

    messages = build_frame_analysis_messages(
        frame_paths,
        40.0,
        "프레임 분석 프롬프트",
    )

    assert messages[0] == {
        "role": "system",
        "content": "프레임 분석 프롬프트",
    }
    # system prompt, PRODUCT_INVENTORY, then one message per frame
    assert len(messages) == 4
    assert "[PRODUCT_INVENTORY]" in messages[1]["content"]
    assert messages[2]["content"][0]["type"] == "image_url"
    first_data_uri = messages[2]["content"][0]["dataUri"]["data"]
    assert first_data_uri.startswith("data:image/jpeg;base64,")
    assert base64.b64decode(first_data_uri.split(",", 1)[1]) == b"frame-0"
    assert "2초 부근" in messages[2]["content"][1]["text"]
    assert "10초 부근" in messages[3]["content"][1]["text"]


def test_build_frame_analysis_messages_downscales_oversized_frames(tmp_path):
    from io import BytesIO

    from PIL import Image

    frame_path = tmp_path / "sample_frame_01.jpg"
    Image.new("RGB", (1080, 2400), (120, 60, 30)).save(frame_path, "JPEG")

    messages = build_frame_analysis_messages([frame_path], 40.0, "프롬프트")

    data_uri = messages[2]["content"][0]["dataUri"]["data"]
    assert data_uri.startswith("data:image/jpeg;base64,")
    decoded = base64.b64decode(data_uri.split(",", 1)[1])
    width, height = Image.open(BytesIO(decoded)).size
    assert max(width, height) <= 1280


def test_parse_frame_analysis_response_extracts_visible_text():
    content = json.dumps(
        {
            "frames": [
                {"frame_index": 1, "visible_text": ["SOONSHOT", "Watch now"]},
                {"frame_index": 2, "visible_text": "SOONSHOT"},
            ],
            "video_visual_summary": "앱 화면이 보임",
            "uncertainties": [],
        },
        ensure_ascii=False,
    )

    ocr_text, visual_evidence = parse_frame_analysis_response(content)

    assert ocr_text.splitlines() == ["SOONSHOT", "Watch now"]
    assert '"video_visual_summary": "앱 화면이 보임"' in visual_evidence


def test_parse_frame_analysis_response_repairs_unquoted_array_text():
    content = """
{
  "frames": [
    {
      "frame_index": 1,
      "timestamp_label": "2.985초 부근",
      "visible_text": ["hersteller"],
      "objects": ["hersteller" 병들, 꽃병, 팔찌, 액자, 상자],
      "brands_logos": ["hersteller"],
      "scene": "제품이 진열된 장면",
      "actions": [],
      "visual_style": "밝은 제품 소개 영상"
    }
  ],
  "video_visual_summary": "제품 사용 장면",
  "uncertainties": []
}
"""

    ocr_text, visual_evidence = parse_frame_analysis_response(content)
    payload = json.loads(visual_evidence)

    assert ocr_text == "hersteller"
    assert payload["frames"][0]["objects"] == [
        "hersteller 병들",
        "꽃병",
        "팔찌",
        "액자",
        "상자",
    ]
    assert any(
        str(value).startswith("FRAME_JSON_LOCALLY_REPAIRED:")
        for value in payload["uncertainties"]
    )


def test_frame_repair_request_uses_hcx007_structured_output():
    body = video_evidence_extractor._build_frame_repair_request_body(
        '{"frames": [oops]}',
        "invalid JSON",
        8192,
    )

    assert body["maxCompletionTokens"] == 4096
    assert "thinking" not in body
    assert body["responseFormat"]["type"] == "json"
    assert body["responseFormat"]["schema"]["required"] == [
        "frames",
        "cross_frame_actions",
        "video_visual_summary",
        "uncertainties",
    ]


def test_enrich_video_evidence_uses_saved_mp4_frames(monkeypatch, tmp_path):
    video_path = tmp_path / "sample.mp4"
    video_path.write_bytes(b"fake-mp4")
    for index in range(2):
        (tmp_path / f"sample_frame_{index + 1:02d}.jpg").write_bytes(
            f"frame-{index}".encode()
        )
    prompt_path = tmp_path / "frame_prompt.txt"
    prompt_path.write_text("프레임을 JSON으로 분석", encoding="utf-8")
    raw_path = tmp_path / "raw_frame_response.json"
    captured = {}
    response_content = json.dumps(
        {
            "frames": [
                {
                    "frame_index": 1,
                    "timestamp_label": "2초",
                    "visible_text": ["SOONSHOT"],
                    "objects": ["휴대전화", "앱 화면"],
                    "brands_logos": ["SOONSHOT"],
                    "scene": "앱 탐색 화면",
                    "actions": ["스크롤"],
                    "visual_style": "밝음",
                },
                {
                    "frame_index": 2,
                    "timestamp_label": "38초",
                    "visible_text": ["Watch now"],
                    "objects": ["휴대전화"],
                    "brands_logos": [],
                    "scene": "엔딩",
                    "actions": [],
                    "visual_style": "밝음",
                },
            ],
            "video_visual_summary": "SOONSHOT 앱 소개 영상",
            "uncertainties": [],
        },
        ensure_ascii=False,
    )

    def fake_request(_base_url, model, _api_key, request_body):
        captured.update(model=model, request_body=request_body)
        return response_content

    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setenv("VIDEO_FRAME_ANALYSIS", "on")
    monkeypatch.delenv("CLOVA_SPEECH_INVOKE_URL", raising=False)
    monkeypatch.delenv("CLOVA_SPEECH_SECRET", raising=False)
    monkeypatch.setattr(video_evidence_extractor, "FRAME_PROMPT_PATH", prompt_path)
    monkeypatch.setattr(
        video_evidence_extractor,
        "RAW_FRAME_RESPONSE_PATH",
        raw_path,
    )
    monkeypatch.setattr(
        video_evidence_extractor,
        "_request_clova_content",
        fake_request,
    )
    video = make_video(video_path)

    enrich_video_evidence(video)

    assert captured["model"] == "HCX-005"
    assert len(captured["request_body"]["messages"]) == 4
    assert AUTO_FRAME_OCR_MARKER in video.ocr_text
    assert "SOONSHOT" in video.ocr_text
    assert AUTO_FRAME_ANALYSIS_MARKER in video.detected_objects_text
    assert "앱 탐색 화면" in video.detected_objects_text
    assert raw_path.exists()


def test_enrich_video_evidence_repairs_invalid_frame_json(monkeypatch, tmp_path):
    video_path = tmp_path / "sample.mp4"
    video_path.write_bytes(b"fake-mp4")
    (tmp_path / "sample_frame_01.jpg").write_bytes(b"frame")
    prompt_path = tmp_path / "frame_prompt.txt"
    prompt_path.write_text("프레임을 JSON으로 분석", encoding="utf-8")
    raw_path = tmp_path / "raw_frame_response.json"
    repaired_path = tmp_path / "repaired_frame_response.json"
    malformed_content = '{"frames": [oops]}'
    repaired_content = json.dumps(
        {
            "frames": [
                {
                    "frame_index": 1,
                    "timestamp_label": "2초",
                    "visible_text": ["hersteller"],
                    "objects": ["바디워시"],
                    "brands_logos": ["hersteller"],
                    "scene": "욕실",
                    "actions": ["제품을 듦"],
                    "visual_style": "밝음",
                }
            ],
            "video_visual_summary": "바디워시 소개 영상",
            "uncertainties": [],
        },
        ensure_ascii=False,
    )
    calls = []

    def fake_request(_base_url, model, _api_key, request_body):
        calls.append((model, request_body))
        return malformed_content if len(calls) == 1 else repaired_content

    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setenv("VIDEO_FRAME_ANALYSIS", "on")
    monkeypatch.setenv("VIDEO_FRAME_REPAIR_MODEL", "HCX-007")
    monkeypatch.delenv("CLOVA_SPEECH_INVOKE_URL", raising=False)
    monkeypatch.delenv("CLOVA_SPEECH_SECRET", raising=False)
    monkeypatch.setattr(video_evidence_extractor, "FRAME_PROMPT_PATH", prompt_path)
    monkeypatch.setattr(
        video_evidence_extractor,
        "RAW_FRAME_RESPONSE_PATH",
        raw_path,
    )
    monkeypatch.setattr(
        video_evidence_extractor,
        "REPAIRED_FRAME_RESPONSE_PATH",
        repaired_path,
    )
    monkeypatch.setattr(
        video_evidence_extractor,
        "_request_clova_content",
        fake_request,
    )
    video = make_video(video_path)

    enrich_video_evidence(video)

    assert [model for model, _body in calls] == ["HCX-005", "HCX-007"]
    assert calls[1][1]["responseFormat"]["type"] == "json"
    assert "thinking" not in calls[1][1]
    assert raw_path.read_text(encoding="utf-8") == malformed_content
    assert repaired_path.read_text(encoding="utf-8") == repaired_content
    assert "바디워시 소개 영상" in video.detected_objects_text


def test_salvage_frame_analysis_response_preserves_valid_frames():
    content = """
응답 앞부분
{
  "frame_index": 1,
  "timestamp_label": "2초",
  "visible_text": ["hersteller"],
  "objects": ["바디워시"],
  "brands_logos": ["hersteller"],
  "scene": "욕실",
  "actions": ["제품을 듦"],
  "visual_style": "밝음"
}
응답 뒷부분이 손상됨
"""

    salvaged = video_evidence_extractor._salvage_frame_analysis_response(content)

    assert salvaged is not None
    ocr_text, visual_evidence = salvaged
    payload = json.loads(visual_evidence)
    assert ocr_text == "hersteller"
    assert len(payload["frames"]) == 1
    assert payload["frames"][0]["objects"] == ["바디워시"]
    assert any(
        str(value).startswith("FRAME_JSON_PARTIALLY_SALVAGED:")
        for value in payload["uncertainties"]
    )


def test_build_product_inventory_uses_aliases_in_use():
    campaign = SimpleNamespace(brand_name="라운드랩", product_names=["선세럼", "크림"])
    items = [
        SimpleNamespace(applicable_product="product1"),
        SimpleNamespace(applicable_product="product1|product2"),
        SimpleNamespace(applicable_product="UNSPECIFIED"),
    ]

    inventory = build_product_inventory(campaign, items)

    assert [entry["product_id"] for entry in inventory] == ["product1", "product2"]
    assert inventory[0]["product_name"] == "선세럼"
    assert inventory[1]["product_name"] == "크림"
    assert inventory[0]["brand_name"] == "라운드랩"


def test_build_product_inventory_falls_back_to_campaign_product_names():
    campaign = SimpleNamespace(brand_name="허스텔러", product_names=["바디워시", "바디로션"])
    items = [SimpleNamespace(applicable_product="UNSPECIFIED")]

    inventory = build_product_inventory(campaign, items)

    assert [entry["product_id"] for entry in inventory] == ["product1", "product2"]
    assert [entry["product_name"] for entry in inventory] == ["바디워시", "바디로션"]


def test_build_product_inventory_is_empty_without_products():
    campaign = SimpleNamespace(brand_name="브랜드", product_names=[])

    assert build_product_inventory(campaign, []) == []


def test_parse_frame_analysis_response_demotes_unknown_product_ids():
    content = json.dumps(
        {
            "frames": [
                {
                    "frame_index": 1,
                    "visible_text": ["SOONSHOT"],
                    "product_candidates": [
                        {
                            "product_id": "아라연꽃세럼",
                            "visual_evidence": "라벨이 보임",
                            "confidence": 0.95,
                        },
                        {
                            "product_id": "product1",
                            "visual_evidence": "패키지 일치",
                            "confidence": 0.8,
                        },
                    ],
                }
            ],
            "cross_frame_actions": [
                {
                    "action": "제품을 피부에 바름",
                    "target_product": "made_up_product",
                    "frame_indices": [1],
                    "timestamp_labels": ["00:02"],
                }
            ],
            "video_visual_summary": "제품 사용 장면",
            "uncertainties": [],
        },
        ensure_ascii=False,
    )

    _ocr_text, visual_evidence = parse_frame_analysis_response(content)
    payload = json.loads(visual_evidence)

    candidates = payload["frames"][0]["product_candidates"]
    assert candidates[0]["product_id"] == "UNRESOLVED"
    assert candidates[1]["product_id"] == "product1"
    assert payload["cross_frame_actions"][0]["target_product"] == "UNRESOLVED"
    assert any(
        str(value).startswith("PRODUCT_ID_UNRESOLVED:")
        for value in payload["uncertainties"]
    )
