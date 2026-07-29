import base64
from pathlib import Path


VALID_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def test_complete_demo_flow(client, monkeypatch):
    # Pin the deterministic rule-based evaluator so the exact score/verdict
    # assertions below don't depend on live CLOVA responses.
    monkeypatch.setenv("VIDEO_EVALUATION_PROVIDER", "rule_based")
    campaign_response = client.post(
        "/campaigns",
        json={
            "name": "선크림 UGC 캠페인",
            "brand_name": "Carrots Beauty",
            "product_names": ["선크림"],
        },
    )
    assert campaign_response.status_code == 201
    campaign_id = campaign_response.json()["id"]

    guidelines_response = client.post(
        f"/campaigns/{campaign_id}/guidelines/normalize",
        json={
            "raw_guideline_text": (
                "제품명을 영상 내에서 1회 이상 언급해야 한다.\n"
                "영상 초반에 제품 패키지가 노출되어야 한다.\n"
                "화면 자막에 제품명을 표기해야 한다.\n"
                "타 브랜드 제품이 노출되면 안 된다.\n"
                "밝고 자연스러운 분위기로 제작해야 한다."
            )
        },
    )
    assert guidelines_response.status_code == 201
    assert len(guidelines_response.json()) == 5

    upload_response = client.post(
        f"/campaigns/{campaign_id}/videos",
        files={"file": ("sample.mp4", b"fake-video-data", "video/mp4")},
        data={
            "duration_seconds": "34",
            "caption_text": "오늘 사용한 선크림 후기입니다. #carrotsbeauty",
            "transcript_text": "오늘은 이 선크림을 직접 사용해봤습니다.",
            "ocr_text": "촉촉한 데일리 선크림",
            "detected_objects_text": "선크림, 제품 패키지",
        },
    )
    assert upload_response.status_code == 201
    video_id = upload_response.json()["id"]
    uploaded_video_path = Path(upload_response.json()["file_path"])

    analyze_response = client.post(f"/videos/{video_id}/analyze")
    assert analyze_response.status_code == 200
    result = analyze_response.json()
    assert result["video_result"]["score"] == 80
    assert result["video_result"]["final_verdict"] == "human_review"
    assert [item["status"] for item in result["item_results"]].count("PASS") == 4
    assert [item["status"] for item in result["item_results"]].count("HUMAN_REVIEW") == 1

    get_result_response = client.get(f"/videos/{video_id}/result")
    assert get_result_response.status_code == 200
    assert get_result_response.json() == result
    frame_evidence_path = (
        uploaded_video_path.parent
        / f"{uploaded_video_path.stem}_frame_evidence.json"
    )
    frame_evidence_path.write_text(
        '{"analysis_status":"success","frames":[]}',
        encoding="utf-8",
    )

    download_response = client.get(f"/videos/{video_id}/evaluation.json")
    assert download_response.status_code == 200
    assert download_response.headers["content-type"].startswith("application/json")
    assert download_response.headers["content-disposition"].endswith(
        f'"video_{video_id}_evaluation_result.json"'
    )
    downloaded = download_response.json()
    assert downloaded["evaluation_status"] == "success"
    assert downloaded["evaluation_error"] is None
    assert downloaded["frame_analysis"]["analysis_status"] == "success"
    assert len(downloaded["items"]) == 5


def test_video_upload_saves_browser_extracted_frames(client):
    campaign_response = client.post(
        "/campaigns",
        json={
            "name": "프레임 테스트",
            "brand_name": "SOONSHOT",
            "product_names": ["앱"],
        },
    )
    campaign_id = campaign_response.json()["id"]

    upload_response = client.post(
        f"/campaigns/{campaign_id}/videos",
        files=[
            ("file", ("sample.mp4", b"fake-video-data", "video/mp4")),
            ("frames", ("frame_01.png", VALID_PNG_BYTES, "image/png")),
            ("frames", ("frame_02.png", VALID_PNG_BYTES, "image/png")),
        ],
        data={"duration_seconds": "12.5"},
    )

    assert upload_response.status_code == 201
    video_path = Path(upload_response.json()["file_path"])
    assert video_path.exists()
    frame_paths = sorted(video_path.parent.glob(f"{video_path.stem}_frame_*"))
    assert len(frame_paths) == 2
    assert frame_paths[0].read_bytes() == VALID_PNG_BYTES


def test_video_evaluation_failure_is_saved_and_downloadable(
    client,
    monkeypatch,
):
    from routers import videos
    from services.video_evaluation_pipeline import VideoEvaluationError

    campaign_response = client.post(
        "/campaigns",
        json={
            "name": "실패 보존 테스트",
            "brand_name": "SOONSHOT",
            "product_names": ["앱"],
        },
    )
    campaign_id = campaign_response.json()["id"]
    guidelines_response = client.post(
        f"/campaigns/{campaign_id}/guidelines/normalize",
        json={"raw_guideline_text": "영상에서 제품명을 언급해야 한다."},
    )
    assert guidelines_response.status_code == 201
    upload_response = client.post(
        f"/campaigns/{campaign_id}/videos",
        files={"file": ("failed.mp4", b"fake-video-data", "video/mp4")},
        data={"transcript_text": "테스트 음성"},
    )
    video_id = upload_response.json()["id"]

    def fail_analysis(*_args, **_kwargs):
        raise VideoEvaluationError("CLOVA 응답 JSON 형식 오류")

    monkeypatch.setattr(videos, "analyze_video", fail_analysis)

    analyze_response = client.post(f"/videos/{video_id}/analyze")

    assert analyze_response.status_code == 200
    result = analyze_response.json()
    assert result["video_result"]["evaluation_status"] == "failed"
    assert result["video_result"]["evaluation_error"] == "CLOVA 응답 JSON 형식 오류"
    assert result["video_result"]["final_verdict"] == "human_review"
    assert result["item_results"][0]["status"] == "HUMAN_REVIEW"
    assert (
        result["item_results"][0]["rejection_reason_code"]
        == "VIDEO_EVALUATION_FAILED"
    )

    download_response = client.get(f"/videos/{video_id}/evaluation.json")
    assert download_response.status_code == 200
    downloaded = download_response.json()
    assert downloaded["evaluation_status"] == "failed"
    assert downloaded["evaluation_error"] == "CLOVA 응답 JSON 형식 오류"
    assert downloaded["items"][0]["status"] == "HUMAN_REVIEW"


def test_video_without_checklist_still_gets_downloadable_failure_result(client):
    campaign_response = client.post(
        "/campaigns",
        json={
            "name": "체크리스트 없음 테스트",
            "brand_name": "SOONSHOT",
            "product_names": ["순샷"],
        },
    )
    campaign_id = campaign_response.json()["id"]
    upload_response = client.post(
        f"/campaigns/{campaign_id}/videos",
        files={"file": ("no-checklist.mp4", b"fake-video-data", "video/mp4")},
    )
    video_id = upload_response.json()["id"]

    analyze_response = client.post(f"/videos/{video_id}/analyze")

    assert analyze_response.status_code == 200
    result = analyze_response.json()
    assert result["video_result"]["evaluation_status"] == "failed"
    assert result["video_result"]["final_verdict"] == "human_review"
    assert "체크리스트" in result["video_result"]["evaluation_error"]
    assert result["item_results"] == []

    result_response = client.get(f"/videos/{video_id}/result")
    assert result_response.status_code == 200
    assert result_response.json() == result

    download_response = client.get(f"/videos/{video_id}/evaluation.json")
    assert download_response.status_code == 200
    assert download_response.headers["cache-control"] == "no-store"
    assert download_response.json()["evaluation_status"] == "failed"
    assert download_response.json()["items"] == []


def test_unexpected_frame_error_replaces_stale_sidecar_and_is_downloadable(
    client,
    monkeypatch,
):
    from routers import videos

    campaign_response = client.post(
        "/campaigns",
        json={
            "name": "예상 밖 오류 보존 테스트",
            "brand_name": "SOONSHOT",
            "product_names": ["앱"],
        },
    )
    campaign_id = campaign_response.json()["id"]
    client.post(
        f"/campaigns/{campaign_id}/guidelines/normalize",
        json={"raw_guideline_text": "영상에서 제품명을 언급해야 한다."},
    )
    upload_response = client.post(
        f"/campaigns/{campaign_id}/videos",
        files={"file": ("unexpected.mp4", b"fake-video-data", "video/mp4")},
    )
    video_id = upload_response.json()["id"]
    video_path = Path(upload_response.json()["file_path"])
    evidence_path = (
        video_path.parent / f"{video_path.stem}_frame_evidence.json"
    )
    evidence_path.write_text(
        '{"analysis_status":"success","frames":[{"scene":"stale"}]}',
        encoding="utf-8",
    )

    def fail_with_os_error(_video):
        raise OSError("disk is temporarily unavailable")

    monkeypatch.setattr(videos, "enrich_video_evidence", fail_with_os_error)

    analyze_response = client.post(f"/videos/{video_id}/analyze")

    assert analyze_response.status_code == 200
    assert analyze_response.json()["video_result"]["evaluation_status"] == "failed"
    download = client.get(f"/videos/{video_id}/evaluation.json").json()
    assert download["frame_analysis"]["analysis_status"] == "failed"
    assert all(
        frame.get("scene") != "stale"
        for frame in download["frame_analysis"]["frames"]
    )
