import base64
import json
from pathlib import Path
from types import SimpleNamespace

from services import video_evidence_extractor
from services.video_evidence_extractor import (
    AUTO_FRAME_ANALYSIS_MARKER,
    AUTO_FRAME_OCR_MARKER,
    build_frame_analysis_messages,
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
    assert len(messages) == 3
    assert messages[1]["content"][0]["type"] == "image_url"
    first_data_uri = messages[1]["content"][0]["dataUri"]["data"]
    assert first_data_uri.startswith("data:image/jpeg;base64,")
    assert base64.b64decode(first_data_uri.split(",", 1)[1]) == b"frame-0"
    assert "2초 부근" in messages[1]["content"][1]["text"]
    assert "10초 부근" in messages[2]["content"][1]["text"]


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
    assert len(captured["request_body"]["messages"]) == 3
    assert AUTO_FRAME_OCR_MARKER in video.ocr_text
    assert "SOONSHOT" in video.ocr_text
    assert AUTO_FRAME_ANALYSIS_MARKER in video.detected_objects_text
    assert "앱 탐색 화면" in video.detected_objects_text
    assert raw_path.exists()
