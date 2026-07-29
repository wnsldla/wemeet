import subprocess
from pathlib import Path

import pytest
from fastapi import HTTPException

from routers import videos


def _create_campaign(client) -> int:
    response = client.post(
        "/campaigns",
        json={
            "name": "업로드 검증 테스트",
            "brand_name": "SOONSHOT",
            "product_names": ["앱"],
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


def _minimal_mp4_header(major_brand: bytes = b"isom") -> bytes:
    compatible_brand = b"mp42" if major_brand != b"qt  " else b"qt  "
    payload = major_brand + b"\x00\x00\x02\x00" + compatible_brand
    return (8 + len(payload)).to_bytes(4, "big") + b"ftyp" + payload


def test_upload_stops_stream_when_size_limit_is_exceeded(
    client,
    monkeypatch,
):
    campaign_id = _create_campaign(client)
    monkeypatch.setenv("VIDEO_MAX_UPLOAD_BYTES", "10")

    response = client.post(
        f"/campaigns/{campaign_id}/videos",
        files={"file": ("too-large.mp4", b"12345678901", "video/mp4")},
    )

    assert response.status_code == 413
    assert list(videos.UPLOAD_DIR.iterdir()) == []


@pytest.mark.parametrize("duration", ["nan", "inf", "-inf"])
def test_upload_rejects_non_finite_browser_duration(client, duration):
    campaign_id = _create_campaign(client)

    response = client.post(
        f"/campaigns/{campaign_id}/videos",
        files={"file": ("invalid-duration.mp4", b"placeholder", "video/mp4")},
        data={"duration_seconds": duration},
    )

    assert response.status_code == 422
    assert list(videos.UPLOAD_DIR.iterdir()) == []


def test_upload_uses_server_duration_and_enforces_server_limit(
    client,
    monkeypatch,
):
    campaign_id = _create_campaign(client)
    monkeypatch.setenv("VIDEO_MAX_DURATION_SECONDS", "600")
    monkeypatch.setattr(videos, "_inspect_uploaded_mp4", lambda _path: 600.01)

    response = client.post(
        f"/campaigns/{campaign_id}/videos",
        files={"file": ("too-long.mp4", b"placeholder", "application/octet-stream")},
        data={"duration_seconds": "1"},
    )

    assert response.status_code == 422
    assert "600" in response.json()["detail"]
    assert list(videos.UPLOAD_DIR.iterdir()) == []


def test_upload_persists_server_duration_instead_of_browser_value(
    client,
    monkeypatch,
):
    campaign_id = _create_campaign(client)
    monkeypatch.setattr(videos, "_inspect_uploaded_mp4", lambda _path: 7.25)

    response = client.post(
        f"/campaigns/{campaign_id}/videos",
        files={"file": ("verified.mp4", b"placeholder", "application/octet-stream")},
        data={"duration_seconds": "1"},
    )

    assert response.status_code == 201
    assert response.json()["duration_seconds"] == 7.25


def test_upload_rejects_non_mp4_filename_before_writing(client):
    campaign_id = _create_campaign(client)

    response = client.post(
        f"/campaigns/{campaign_id}/videos",
        files={"file": ("renamed.avi", b"placeholder", "video/mp4")},
    )

    assert response.status_code == 422
    assert list(videos.UPLOAD_DIR.iterdir()) == []


def test_upload_rejects_oversized_manual_frame_and_cleans_video(
    client,
    monkeypatch,
):
    campaign_id = _create_campaign(client)
    monkeypatch.setenv("VIDEO_MAX_FRAME_UPLOAD_BYTES", "10")

    response = client.post(
        f"/campaigns/{campaign_id}/videos",
        files=[
            ("file", ("sample.mp4", b"placeholder", "video/mp4")),
            ("frames", ("large.png", b"12345678901", "image/png")),
        ],
    )

    assert response.status_code == 413
    assert list(videos.UPLOAD_DIR.iterdir()) == []


def test_upload_rejects_fake_manual_frame_and_cleans_video(client):
    campaign_id = _create_campaign(client)

    response = client.post(
        f"/campaigns/{campaign_id}/videos",
        files=[
            ("file", ("sample.mp4", b"placeholder", "video/mp4")),
            ("frames", ("fake.jpg", b"not-really-a-jpeg", "image/jpeg")),
        ],
    )

    assert response.status_code == 422
    assert list(videos.UPLOAD_DIR.iterdir()) == []


def test_mp4_header_validator_rejects_fake_and_quicktime_files(tmp_path):
    fake_path = tmp_path / "fake.mp4"
    fake_path.write_bytes(b"not-a-video")
    quicktime_path = tmp_path / "quicktime.mp4"
    quicktime_path.write_bytes(_minimal_mp4_header(b"qt  "))

    with pytest.raises(HTTPException) as fake_error:
        videos._validate_mp4_container_header(fake_path)
    with pytest.raises(HTTPException) as quicktime_error:
        videos._validate_mp4_container_header(quicktime_path)

    assert fake_error.value.status_code == 422
    assert quicktime_error.value.status_code == 422


def test_mp4_inspector_requires_decodable_video_and_reads_duration(
    tmp_path,
    monkeypatch,
):
    video_path = tmp_path / "valid.mp4"
    video_path.write_bytes(_minimal_mp4_header())
    monkeypatch.setattr(videos, "resolve_ffmpeg_executable", lambda: "ffmpeg")

    def fake_run(command, **kwargs):
        assert command[command.index("-map") + 1] == "0:v:0"
        assert command[command.index("-protocol_whitelist") + 1] == "file,pipe"
        assert kwargs["timeout"] == videos.DEFAULT_VIDEO_UPLOAD_PROBE_TIMEOUT_SECONDS
        return subprocess.CompletedProcess(
            command,
            0,
            stderr="Duration: 00:02:03.45, start: 0.000000, bitrate: 1 kb/s",
        )

    monkeypatch.setattr(videos.subprocess, "run", fake_run)

    assert videos._inspect_uploaded_mp4(video_path) == 123.45


def test_mp4_inspector_rejects_undecodable_video(tmp_path, monkeypatch):
    video_path = tmp_path / "broken.mp4"
    video_path.write_bytes(_minimal_mp4_header())
    monkeypatch.setattr(videos, "resolve_ffmpeg_executable", lambda: "ffmpeg")
    monkeypatch.setattr(
        videos.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command,
            1,
            stderr="Invalid data found when processing input",
        ),
    )

    with pytest.raises(HTTPException) as error:
        videos._inspect_uploaded_mp4(video_path)

    assert error.value.status_code == 422


def test_mp4_inspector_converts_probe_timeout_to_validation_error(
    tmp_path,
    monkeypatch,
):
    video_path = tmp_path / "slow.mp4"
    video_path.write_bytes(_minimal_mp4_header())
    monkeypatch.setattr(videos, "resolve_ffmpeg_executable", lambda: "ffmpeg")

    def timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("ffmpeg", timeout=60)

    monkeypatch.setattr(videos.subprocess, "run", timeout)

    with pytest.raises(HTTPException) as error:
        videos._inspect_uploaded_mp4(video_path)

    assert error.value.status_code == 422
    assert "제한 시간" in error.value.detail
