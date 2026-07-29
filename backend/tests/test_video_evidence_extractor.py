import base64
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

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
        frame_ids=["FRAME_00011", "FRAME_00012"],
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
    assert "frame_id=FRAME_00011" in messages[2]["content"][1]["text"]
    assert "frame_id=FRAME_00012" in messages[3]["content"][1]["text"]
    assert "2초 부근" in messages[2]["content"][1]["text"]
    assert "10초 부근" in messages[3]["content"][1]["text"]


def test_build_frame_analysis_messages_downscales_oversized_frames(tmp_path):
    from io import BytesIO

    from PIL import Image

    frame_path = tmp_path / "sample_frame_01.jpg"
    Image.new("RGB", (1080, 2400), (120, 60, 30)).save(
        frame_path,
        "JPEG",
    )

    messages = build_frame_analysis_messages(
        [frame_path],
        40.0,
        "프롬프트",
    )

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
                    "frame_id": "FRAME_00001",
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
                    "frame_id": "FRAME_00002",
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
    samples = [
        SimpleNamespace(
            path=tmp_path / f"sample_frame_{index + 1:02d}.jpg",
            timestamp_seconds=timestamp,
            sources=("scene",),
            scene_score=0.5,
        )
        for index, timestamp in enumerate((2.0, 38.0))
    ]
    monkeypatch.setattr(
        video_evidence_extractor,
        "extract_timeline_frames",
        lambda _path: (samples, 40.0),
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
    sample = SimpleNamespace(
        path=tmp_path / "sample_frame_01.jpg",
        timestamp_seconds=2.0,
        sources=("interval",),
        scene_score=None,
    )
    monkeypatch.setattr(
        video_evidence_extractor,
        "extract_timeline_frames",
        lambda _path: ([sample], 40.0),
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


def _request_frame_ids(request_body: dict) -> list[str]:
    frame_ids: list[str] = []
    # Only image messages carry a frame id; the system prompt and the
    # PRODUCT_INVENTORY message are plain strings.
    for message in request_body["messages"]:
        content = message["content"]
        if not isinstance(content, list):
            continue
        match = re.search(r"frame_id=(FRAME_[0-9]{5})", content[1]["text"])
        assert match is not None
        frame_ids.append(match.group(1))
    return frame_ids


def _make_frame_response(frame_ids: list[str], summary: str) -> str:
    return json.dumps(
        {
            "frames": [
                {
                    "frame_id": frame_id,
                    "frame_index": index + 1,
                    "timestamp_label": "model timestamp is ignored",
                    "visible_text": [f"text-{frame_id}"],
                    "objects": ["product"],
                    "brands_logos": [],
                    "scene": "product scene",
                    "actions": [],
                    "visual_style": "natural",
                }
                for index, frame_id in enumerate(frame_ids)
            ],
            "video_visual_summary": summary,
            "uncertainties": [],
        }
    )


def _make_timeline_samples(tmp_path: Path, count: int) -> list:
    samples = []
    for index in range(count):
        frame_path = tmp_path / f"timeline_{index + 1:02d}.jpg"
        frame_path.write_bytes(f"frame-{index}".encode())
        samples.append(
            SimpleNamespace(
                path=frame_path,
                timestamp_seconds=float(index),
                sources=("scene",),
                scene_score=0.5,
            )
        )
    return samples


def _make_ffmpeg_timeline_samples(
    tmp_path: Path,
    video_stem: str,
    count: int,
) -> list:
    frame_dir = tmp_path / f"{video_stem}_timeline_frames"
    frame_dir.mkdir()
    samples = []
    for index in range(count):
        frame_path = frame_dir / f"interval_{index + 1:06d}.jpg"
        frame_path.write_bytes(f"frame-{index}".encode())
        samples.append(
            SimpleNamespace(
                path=frame_path,
                timestamp_seconds=float(index),
                sources=("interval",),
                scene_score=None,
            )
        )
    return samples


@pytest.mark.parametrize(
    ("frame_values", "warning_prefix"),
    [
        (
            {
                "visible_text": ["N/A"],
                "objects": ["없음"],
                "brands_logos": ["unknown"],
                "actions": ["분석 불가"],
                "scene": "확인 불가",
                "visual_style": "not visible",
            },
            "FRAME_EVIDENCE_PLACEHOLDER_IGNORED:",
        ),
        (
            {
                "visible_text": [123],
                "objects": [{}],
                "brands_logos": {"name": "brand"},
                "actions": [None],
                "scene": 123,
                "visual_style": {"name": "natural"},
            },
            "FRAME_EVIDENCE_INVALID_TYPE:",
        ),
    ],
)
def test_normalize_batch_frames_rejects_non_observations(
    tmp_path,
    frame_values,
    warning_prefix,
):
    sample = _make_timeline_samples(tmp_path, 1)[0]
    payload = {
        "frames": [
            {
                "frame_id": "FRAME_00001",
                "frame_index": 1,
                **frame_values,
            }
        ]
    }

    frames, warnings = video_evidence_extractor._normalize_batch_frames(
        payload,
        [sample],
        1,
        ["FRAME_00001"],
    )

    frame = frames[0]
    assert frame["analysis_status"] == "missing"
    assert frame["visible_text"] == []
    assert frame["objects"] == []
    assert frame["brands_logos"] == []
    assert frame["actions"] == []
    assert frame["scene"] == ""
    assert frame["visual_style"] == ""
    assert any(warning.startswith(warning_prefix) for warning in warnings)


def test_normalize_batch_frames_keeps_concrete_evidence_only(tmp_path):
    sample = _make_timeline_samples(tmp_path, 1)[0]
    payload = {
        "frames": [
            {
                "frame_id": "FRAME_00001",
                "frame_index": 1,
                "visible_text": [],
                "objects": ["없음", "제품 병"],
                "brands_logos": [],
                "actions": [],
                "scene": "분석 불가",
                "visual_style": "natural lighting",
            }
        ]
    }

    frames, warnings = video_evidence_extractor._normalize_batch_frames(
        payload,
        [sample],
        1,
        ["FRAME_00001"],
    )

    frame = frames[0]
    assert frame["analysis_status"] == "success"
    assert frame["objects"] == ["제품 병"]
    assert frame["scene"] == ""
    assert frame["visual_style"] == "natural lighting"
    assert any(
        warning.startswith("FRAME_EVIDENCE_PLACEHOLDER_IGNORED:")
        for warning in warnings
    )


def test_request_frame_batch_ignores_debug_write_failure(monkeypatch, tmp_path):
    sample = _make_timeline_samples(tmp_path, 1)[0]
    blocked_parent = tmp_path / "not-a-directory"
    blocked_parent.write_text("file", encoding="utf-8")
    monkeypatch.setattr(
        video_evidence_extractor,
        "RAW_FRAME_RESPONSE_PATH",
        blocked_parent / "raw.json",
    )
    response = _make_frame_response(["FRAME_00001"], "valid response")
    monkeypatch.setattr(
        video_evidence_extractor,
        "_request_clova_content",
        lambda *_args, **_kwargs: response,
    )

    payload = video_evidence_extractor._request_frame_batch(
        make_video(tmp_path / "sample.mp4", duration_seconds=1.0),
        [sample],
        1,
        base_url="https://example.invalid",
        model="HCX-005",
        api_key="test",
        max_tokens=100,
        prompt_text="Analyze the frame.",
        frame_ids=["FRAME_00001"],
    )

    assert payload["frames"][0]["frame_id"] == "FRAME_00001"


def _configure_frame_analysis(monkeypatch, tmp_path: Path, fake_request) -> None:
    prompt_path = tmp_path / "frame_prompt.txt"
    prompt_path.write_text("Analyze every supplied image.", encoding="utf-8")
    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setattr(video_evidence_extractor, "FRAME_PROMPT_PATH", prompt_path)
    monkeypatch.setattr(
        video_evidence_extractor,
        "RAW_FRAME_RESPONSE_PATH",
        tmp_path / "raw.json",
    )
    monkeypatch.setattr(
        video_evidence_extractor,
        "_request_clova_content",
        fake_request,
    )


def test_analyze_frames_keeps_single_batch_when_ids_match(
    monkeypatch,
    tmp_path,
):
    video_path = tmp_path / "sample.mp4"
    video_path.write_bytes(b"fake-mp4")
    samples = _make_timeline_samples(tmp_path, 5)
    calls = []

    def fake_request(_base_url, _model, _api_key, request_body):
        frame_ids = _request_frame_ids(request_body)
        calls.append(frame_ids)
        return _make_frame_response(frame_ids, "complete batch")

    _configure_frame_analysis(monkeypatch, tmp_path, fake_request)

    _ocr_text, visual_evidence = video_evidence_extractor._analyze_frames(
        make_video(video_path, duration_seconds=5.0),
        samples,
    )
    payload = json.loads(visual_evidence)

    assert calls == [[f"FRAME_{index:05d}" for index in range(1, 6)]]
    assert payload["analysis_status"] == "success"
    assert [frame["frame_id"] for frame in payload["frames"]] == calls[0]


def test_analyze_frames_retries_every_frame_when_batch_omits_one(
    monkeypatch,
    tmp_path,
):
    video_path = tmp_path / "sample.mp4"
    video_path.write_bytes(b"fake-mp4")
    samples = _make_timeline_samples(tmp_path, 5)
    calls = []

    def fake_request(_base_url, _model, _api_key, request_body):
        frame_ids = _request_frame_ids(request_body)
        calls.append(frame_ids)
        response_ids = frame_ids[:-1] if len(calls) == 1 else frame_ids
        return _make_frame_response(response_ids, f"call-{len(calls)}")

    _configure_frame_analysis(monkeypatch, tmp_path, fake_request)

    _ocr_text, visual_evidence = video_evidence_extractor._analyze_frames(
        make_video(video_path, duration_seconds=5.0),
        samples,
    )
    payload = json.loads(visual_evidence)

    expected_ids = [f"FRAME_{index:05d}" for index in range(1, 6)]
    assert calls == [expected_ids] + [[frame_id] for frame_id in expected_ids]
    assert payload["analysis_status"] == "success"
    assert payload["analyzed_frame_count"] == 5
    assert [frame["frame_id"] for frame in payload["frames"]] == expected_ids
    assert payload["batch_summaries"][0]["analysis_mode"] == (
        "individual_reanalysis"
    )
    debug_names = {
        path.name
        for path in (tmp_path / "video_frame_batches").iterdir()
    }
    assert len(debug_names) == 6
    assert any("primary" in name for name in debug_names)
    assert all(
        any(frame_id.lower() in name for name in debug_names)
        for frame_id in expected_ids
    )


def test_analyze_frames_retries_batch_with_wrong_frame_id(
    monkeypatch,
    tmp_path,
):
    video_path = tmp_path / "sample.mp4"
    video_path.write_bytes(b"fake-mp4")
    samples = _make_timeline_samples(tmp_path, 5)
    calls = []

    def fake_request(_base_url, _model, _api_key, request_body):
        frame_ids = _request_frame_ids(request_body)
        calls.append(frame_ids)
        if len(calls) == 1:
            response_ids = [*frame_ids[:-1], "FRAME_99999"]
        else:
            response_ids = frame_ids
        return _make_frame_response(response_ids, f"call-{len(calls)}")

    _configure_frame_analysis(monkeypatch, tmp_path, fake_request)

    _ocr_text, visual_evidence = video_evidence_extractor._analyze_frames(
        make_video(video_path, duration_seconds=5.0),
        samples,
    )
    payload = json.loads(visual_evidence)

    assert len(calls) == 6
    assert payload["analysis_status"] == "success"
    assert [frame["frame_id"] for frame in payload["frames"]] == [
        f"FRAME_{index:05d}" for index in range(1, 6)
    ]
    assert any(
        value.startswith("FRAME_BATCH_IDENTITY_MISMATCH:")
        for value in payload["uncertainties"]
    )


def test_analyze_frames_preserves_only_failed_individual_retry(
    monkeypatch,
    tmp_path,
):
    video_path = tmp_path / "sample.mp4"
    video_path.write_bytes(b"fake-mp4")
    samples = _make_timeline_samples(tmp_path, 5)
    calls = []

    def fake_request(_base_url, _model, _api_key, request_body):
        frame_ids = _request_frame_ids(request_body)
        calls.append(frame_ids)
        if frame_ids == ["FRAME_00003"]:
            raise video_evidence_extractor.VideoEvaluationError(
                "single frame failed"
            )
        response_ids = frame_ids[:-1] if len(calls) == 1 else frame_ids
        return _make_frame_response(response_ids, f"call-{len(calls)}")

    _configure_frame_analysis(monkeypatch, tmp_path, fake_request)

    _ocr_text, visual_evidence = video_evidence_extractor._analyze_frames(
        make_video(video_path, duration_seconds=5.0),
        samples,
    )
    payload = json.loads(visual_evidence)

    assert len(calls) == 6
    assert payload["analysis_status"] == "partial"
    assert payload["analyzed_frame_count"] == 4
    assert [
        frame["frame_id"]
        for frame in payload["frames"]
        if frame["analysis_status"] == "failed"
    ] == ["FRAME_00003"]
    assert payload["batch_errors"] == [
        {
            "batch_index": 1,
            "frame_indexes": [3],
            "frame_ids": ["FRAME_00003"],
            "reanalysis_mode": "individual",
            "error": "single frame failed",
        }
    ]


def test_analyze_frames_sends_twelve_frames_as_five_five_two(
    monkeypatch,
    tmp_path,
):
    video_path = tmp_path / "sample.mp4"
    video_path.write_bytes(b"fake-mp4")
    prompt_path = tmp_path / "frame_prompt.txt"
    prompt_path.write_text("Analyze every supplied image.", encoding="utf-8")
    samples = []
    for index in range(12):
        frame_path = tmp_path / f"timeline_{index + 1:02d}.jpg"
        frame_path.write_bytes(f"frame-{index}".encode())
        samples.append(
            SimpleNamespace(
                path=frame_path,
                timestamp_seconds=index * 1.25,
                sources=("interval",),
                scene_score=None,
            )
        )
    calls = []

    def fake_request(_base_url, model, _api_key, request_body):
        image_count = len(request_body["messages"]) - 2
        calls.append((model, image_count))
        return _make_frame_response(
            _request_frame_ids(request_body),
            f"batch-{len(calls)}",
        )

    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setattr(video_evidence_extractor, "FRAME_PROMPT_PATH", prompt_path)
    monkeypatch.setattr(
        video_evidence_extractor,
        "RAW_FRAME_RESPONSE_PATH",
        tmp_path / "raw.json",
    )
    monkeypatch.setattr(
        video_evidence_extractor,
        "_request_clova_content",
        fake_request,
    )
    video = make_video(video_path, duration_seconds=20.0)

    _ocr_text, visual_evidence = video_evidence_extractor._analyze_frames(
        video,
        samples,
    )
    payload = json.loads(visual_evidence)

    assert calls == [("HCX-005", 5), ("HCX-005", 5), ("HCX-005", 2)]
    assert payload["analysis_status"] == "success"
    assert payload["batch_count"] == 3
    assert len(payload["frames"]) == 12
    assert [frame["frame_index"] for frame in payload["frames"]] == list(
        range(1, 13)
    )
    assert payload["frames"][7]["timestamp_seconds"] == 8.75
    assert payload["frames"][7]["timestamp_label"] == "00:08.750"


def test_analyze_frames_keeps_successful_batches_when_one_batch_fails(
    monkeypatch,
    tmp_path,
):
    video_path = tmp_path / "sample.mp4"
    video_path.write_bytes(b"fake-mp4")
    prompt_path = tmp_path / "frame_prompt.txt"
    prompt_path.write_text("Analyze every supplied image.", encoding="utf-8")
    samples = []
    for index in range(12):
        frame_path = tmp_path / f"timeline_{index + 1:02d}.jpg"
        frame_path.write_bytes(f"frame-{index}".encode())
        samples.append(
            SimpleNamespace(
                path=frame_path,
                timestamp_seconds=float(index),
                sources=("scene",),
                scene_score=0.4,
            )
        )
    call_count = 0

    def fake_request(_base_url, _model, _api_key, request_body):
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise video_evidence_extractor.VideoEvaluationError(
                "second batch failed"
            )
        return _make_frame_response(
            _request_frame_ids(request_body),
            f"batch-{call_count}",
        )

    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setattr(video_evidence_extractor, "FRAME_PROMPT_PATH", prompt_path)
    monkeypatch.setattr(
        video_evidence_extractor,
        "RAW_FRAME_RESPONSE_PATH",
        tmp_path / "raw.json",
    )
    monkeypatch.setattr(
        video_evidence_extractor,
        "_request_clova_content",
        fake_request,
    )
    video = make_video(video_path, duration_seconds=12.0)

    _ocr_text, visual_evidence = video_evidence_extractor._analyze_frames(
        video,
        samples,
    )
    payload = json.loads(visual_evidence)

    assert call_count == 3
    assert payload["analysis_status"] == "partial"
    assert payload["successful_batch_count"] == 2
    assert payload["batch_errors"][0]["frame_indexes"] == [6, 7, 8, 9, 10]
    assert all(
        frame["analysis_status"] == "failed"
        for frame in payload["frames"][5:10]
    )
    assert payload["frames"][10]["analysis_status"] == "success"


def test_analyze_frames_rejects_id_only_results_and_deletes_consumed_jpegs(
    monkeypatch,
    tmp_path,
):
    video_path = tmp_path / "empty.mp4"
    video_path.write_bytes(b"fake-mp4")
    samples = _make_ffmpeg_timeline_samples(tmp_path, "empty", 5)
    manifest_path = tmp_path / "empty_frame_manifest.json"
    manifest_path.write_text('{"coverage":{"duration_seconds":5}}', encoding="utf-8")

    def fake_request(_base_url, _model, _api_key, request_body):
        return json.dumps(
            {
                "frames": [
                    {"frame_id": frame_id}
                    for frame_id in _request_frame_ids(request_body)
                ],
                "video_visual_summary": "",
                "uncertainties": [],
            }
        )

    _configure_frame_analysis(monkeypatch, tmp_path, fake_request)

    with pytest.raises(
        video_evidence_extractor.VideoEvaluationError,
        match="did not return usable visual evidence",
    ):
        video_evidence_extractor._analyze_frames(
            make_video(video_path, duration_seconds=5.0),
            samples,
        )

    assert not any(sample.path.exists() for sample in samples)
    assert not manifest_path.exists()
    failed_evidence = json.loads(
        (tmp_path / "empty_frame_evidence.json").read_text(encoding="utf-8")
    )
    assert failed_evidence["analysis_status"] == "failed"
    assert failed_evidence["analyzed_frame_count"] == 0
    assert len(failed_evidence["frames"]) == 5


def test_analyze_frames_rejects_placeholder_only_results(monkeypatch, tmp_path):
    video_path = tmp_path / "placeholder.mp4"
    video_path.write_bytes(b"fake-mp4")
    samples = _make_ffmpeg_timeline_samples(tmp_path, "placeholder", 1)

    def fake_request(_base_url, _model, _api_key, request_body):
        return json.dumps(
            {
                "frames": [
                    {
                        "frame_id": _request_frame_ids(request_body)[0],
                        "visible_text": ["N/A"],
                        "objects": [{}],
                        "brands_logos": ["unknown"],
                        "actions": ["없음"],
                        "scene": 123,
                        "visual_style": "확인할 수 없습니다.",
                    }
                ],
                "video_visual_summary": "분석 불가",
                "uncertainties": [],
            },
            ensure_ascii=False,
        )

    _configure_frame_analysis(monkeypatch, tmp_path, fake_request)

    with pytest.raises(
        video_evidence_extractor.VideoEvaluationError,
        match="did not return usable visual evidence",
    ):
        video_evidence_extractor._analyze_frames(
            make_video(video_path, duration_seconds=1.0),
            samples,
        )

    failed_evidence = json.loads(
        (tmp_path / "placeholder_frame_evidence.json").read_text(
            encoding="utf-8"
        )
    )
    assert failed_evidence["analysis_status"] == "failed"
    assert failed_evidence["analyzed_frame_count"] == 0
    assert failed_evidence["frames"][0]["analysis_status"] == "missing"


def test_analyze_frames_marks_only_empty_frame_partial_and_cleans_batch(
    monkeypatch,
    tmp_path,
):
    video_path = tmp_path / "partial.mp4"
    video_path.write_bytes(b"fake-mp4")
    samples = _make_ffmpeg_timeline_samples(tmp_path, "partial", 5)

    def fake_request(_base_url, _model, _api_key, request_body):
        frame_ids = _request_frame_ids(request_body)
        payload = json.loads(_make_frame_response(frame_ids, "partial batch"))
        payload["frames"][-1] = {"frame_id": frame_ids[-1]}
        return json.dumps(payload)

    _configure_frame_analysis(monkeypatch, tmp_path, fake_request)

    _ocr_text, visual_evidence = video_evidence_extractor._analyze_frames(
        make_video(video_path, duration_seconds=5.0),
        samples,
    )
    payload = json.loads(visual_evidence)

    assert payload["analysis_status"] == "partial"
    assert payload["analyzed_frame_count"] == 4
    assert payload["frames"][-1]["analysis_status"] == "missing"
    assert any(
        value.startswith("FRAME_VISUAL_EVIDENCE_EMPTY:")
        for value in payload["uncertainties"]
    )
    assert not any(sample.path.exists() for sample in samples)


def test_individual_reanalysis_finishes_before_batch_files_are_deleted(
    monkeypatch,
    tmp_path,
):
    video_path = tmp_path / "fallback.mp4"
    video_path.write_bytes(b"fake-mp4")
    samples = _make_ffmpeg_timeline_samples(tmp_path, "fallback", 5)
    calls = 0

    def fake_request(_base_url, _model, _api_key, request_body):
        nonlocal calls
        calls += 1
        frame_ids = _request_frame_ids(request_body)
        for frame_id in frame_ids:
            frame_index = int(frame_id.removeprefix("FRAME_")) - 1
            assert samples[frame_index].path.exists()
        response_ids = frame_ids[:-1] if calls == 1 else frame_ids
        return _make_frame_response(response_ids, f"call-{calls}")

    _configure_frame_analysis(monkeypatch, tmp_path, fake_request)

    _ocr_text, visual_evidence = video_evidence_extractor._analyze_frames(
        make_video(video_path, duration_seconds=5.0),
        samples,
    )

    assert json.loads(visual_evidence)["analysis_status"] == "success"
    assert calls == 6
    assert not any(sample.path.exists() for sample in samples)


def test_enrich_finally_cleans_remaining_timeline_files_on_unexpected_error(
    monkeypatch,
    tmp_path,
):
    video_path = tmp_path / "unexpected.mp4"
    video_path.write_bytes(b"fake-mp4")
    samples = _make_ffmpeg_timeline_samples(tmp_path, "unexpected", 3)
    manifest_path = tmp_path / "unexpected_frame_manifest.json"
    manifest_path.write_text('{"coverage":{}}', encoding="utf-8")
    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setenv("VIDEO_FRAME_ANALYSIS", "on")
    monkeypatch.delenv("CLOVA_SPEECH_INVOKE_URL", raising=False)
    monkeypatch.delenv("CLOVA_SPEECH_SECRET", raising=False)
    monkeypatch.setattr(
        video_evidence_extractor,
        "extract_timeline_frames",
        lambda _path: (samples, 3.0),
    )
    monkeypatch.setattr(
        video_evidence_extractor,
        "_analyze_frames",
        lambda _video, _samples, _items=None: (_ for _ in ()).throw(
            RuntimeError("unexpected")
        ),
    )

    with pytest.raises(RuntimeError, match="unexpected"):
        video_evidence_extractor.enrich_video_evidence(
            make_video(video_path, duration_seconds=3.0)
        )

    assert not any(sample.path.exists() for sample in samples)
    assert not manifest_path.exists()


def test_enrich_rejects_empty_frame_extraction(monkeypatch, tmp_path):
    video_path = tmp_path / "empty-extraction.mp4"
    video_path.write_bytes(b"fake-mp4")
    monkeypatch.setenv("CLOVA_STUDIO_API_KEY", "nv-test-key")
    monkeypatch.setenv("VIDEO_FRAME_ANALYSIS", "on")
    monkeypatch.delenv("CLOVA_SPEECH_INVOKE_URL", raising=False)
    monkeypatch.delenv("CLOVA_SPEECH_SECRET", raising=False)
    monkeypatch.setattr(
        video_evidence_extractor,
        "extract_timeline_frames",
        lambda _path: ([], 3.0),
    )

    with pytest.raises(
        video_evidence_extractor.VideoEvaluationError,
        match="프레임을 하나도 반환하지 않았습니다",
    ):
        video_evidence_extractor.enrich_video_evidence(
            make_video(video_path, duration_seconds=3.0)
        )


def test_replace_automatic_evidence_updates_stale_timeline():
    existing = (
        "operator note\n\n"
        f"{AUTO_FRAME_ANALYSIS_MARKER}\n"
        '{"analysis_status":"old"}'
    )

    updated = video_evidence_extractor._replace_automatic_evidence(
        existing,
        AUTO_FRAME_ANALYSIS_MARKER,
        '{"analysis_status":"success"}',
    )

    assert updated.startswith("operator note")
    assert updated.count(AUTO_FRAME_ANALYSIS_MARKER) == 1
    assert '"analysis_status":"old"' not in updated
    assert '"analysis_status":"success"' in updated


def test_build_product_inventory_uses_aliases_in_use():
    campaign = SimpleNamespace(brand_name="라운드랩", product_names=["선세럼", "크림"])
    items = [
        SimpleNamespace(applicable_product="product1"),
        SimpleNamespace(applicable_product="product1|product2"),
        SimpleNamespace(applicable_product="UNSPECIFIED"),
    ]

    inventory = build_product_inventory(campaign, items)

    assert [entry["product_id"] for entry in inventory] == ["product1", "product2"]
    assert [entry["product_name"] for entry in inventory] == ["선세럼", "크림"]
    assert inventory[0]["brand_name"] == "라운드랩"


def test_build_product_inventory_falls_back_to_campaign_products():
    campaign = SimpleNamespace(brand_name="허스텔러", product_names=["바디워시", "바디로션"])
    items = [SimpleNamespace(applicable_product="UNSPECIFIED")]

    inventory = build_product_inventory(campaign, items)

    assert [entry["product_id"] for entry in inventory] == ["product1", "product2"]


def test_build_product_inventory_is_empty_without_products():
    assert build_product_inventory(SimpleNamespace(brand_name="B", product_names=[]), []) == []


def test_parse_frame_analysis_response_demotes_unknown_product_ids():
    content = json.dumps(
        {
            "frames": [
                {
                    "frame_index": 1,
                    "visible_text": ["SOONSHOT"],
                    "product_candidates": [
                        {
                            "product_id": "made_up_serum",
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
                    "target_product": "made_up_serum",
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
