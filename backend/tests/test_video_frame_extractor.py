import importlib
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from services import video_frame_extractor
from services.video_evaluation_pipeline import VideoEvaluationError
from services.video_frame_extractor import (
    FrameSample,
    _cap_samples,
    _deduplicate_samples,
    _merge_samples,
    extract_timeline_frames,
    resolve_ffmpeg_executable,
)


FFMPEG_ENVIRONMENT_VARIABLES = (
    "VIDEO_FFMPEG_PATH",
    "FFMPEG_PATH",
    "IMAGEIO_FFMPEG_EXE",
    "VIDEO_TIMELINE_INTERVAL_SECONDS",
    "VIDEO_TIMELINE_SCENE_THRESHOLD",
    "VIDEO_TIMELINE_MAX_FRAMES",
    "VIDEO_TIMELINE_MIN_GAP_SECONDS",
    "VIDEO_TIMELINE_FRAME_WIDTH",
    "VIDEO_TIMELINE_JPEG_QUALITY",
    "VIDEO_FFMPEG_TIMEOUT_SECONDS",
)


@pytest.fixture(autouse=True)
def clear_ffmpeg_environment(monkeypatch):
    for variable_name in FFMPEG_ENVIRONMENT_VARIABLES:
        monkeypatch.delenv(variable_name, raising=False)


def _make_executable(tmp_path: Path, name: str = "ffmpeg.exe") -> Path:
    executable = tmp_path / name
    executable.write_bytes(b"fake ffmpeg")
    return executable


def test_resolve_ffmpeg_prefers_video_specific_environment_path(
    tmp_path,
    monkeypatch,
):
    preferred = _make_executable(tmp_path, "preferred ffmpeg.exe")
    secondary = _make_executable(tmp_path, "secondary ffmpeg.exe")
    monkeypatch.setenv("VIDEO_FFMPEG_PATH", str(preferred))
    monkeypatch.setenv("FFMPEG_PATH", str(secondary))
    monkeypatch.setattr(shutil, "which", lambda _name: None)

    assert resolve_ffmpeg_executable() == str(preferred.resolve())


def test_resolve_ffmpeg_uses_lazy_imageio_fallback(tmp_path, monkeypatch):
    bundled = _make_executable(tmp_path, "bundled ffmpeg.exe")
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name: (
            SimpleNamespace(get_ffmpeg_exe=lambda: str(bundled))
            if name == "imageio_ffmpeg"
            else importlib.import_module(name)
        ),
    )

    assert resolve_ffmpeg_executable() == str(bundled.resolve())


def test_resolve_ffmpeg_uses_local_imageio_binary_fallback(tmp_path, monkeypatch):
    bundled = _make_executable(tmp_path, "local ffmpeg.exe")
    monkeypatch.setattr(shutil, "which", lambda _name: None)

    def fail_import(_name):
        raise ImportError("not installed in this interpreter")

    monkeypatch.setattr(importlib, "import_module", fail_import)
    monkeypatch.setattr(
        video_frame_extractor,
        "_resolve_local_imageio_ffmpeg_executable",
        lambda: str(bundled),
    )

    assert resolve_ffmpeg_executable() == str(bundled)


def test_resolve_ffmpeg_reports_actionable_error_when_unavailable(
    monkeypatch,
):
    monkeypatch.setattr(shutil, "which", lambda _name: None)

    def fail_import(_name):
        raise ImportError("not installed")

    monkeypatch.setattr(importlib, "import_module", fail_import)
    monkeypatch.setattr(
        video_frame_extractor,
        "_resolve_local_imageio_ffmpeg_executable",
        lambda: None,
    )

    with pytest.raises(
        VideoEvaluationError,
        match="VIDEO_FFMPEG_PATH",
    ) as exc_info:
        resolve_ffmpeg_executable()

    assert exc_info.value.status_code == 500


def _install_successful_ffmpeg_mock(
    monkeypatch,
    tmp_path: Path,
) -> tuple[Path, list[tuple[list[str], dict]]]:
    executable = _make_executable(tmp_path, "ffmpeg mock.exe")
    monkeypatch.setenv("VIDEO_FFMPEG_PATH", str(executable))
    calls: list[tuple[list[str], dict]] = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        output_pattern = Path(command[-1])
        output_pattern.parent.mkdir(parents=True, exist_ok=True)
        if output_pattern.name.startswith("scene_"):
            timestamps = (1.0, 5.1)
            prefix = "scene"
        elif output_pattern.name.startswith("interval_"):
            timestamps = (0.0, 2.0, 5.0, 6.0)
            prefix = "interval"
        else:
            timestamps = (8.15,)
            prefix = "end"
        for index, _timestamp in enumerate(timestamps, start=1):
            (output_pattern.parent / f"{prefix}_{index:06d}.jpg").write_bytes(
                f"{prefix}-{index}".encode()
            )
        showinfo_lines = "\n".join(
            f"[Parsed_showinfo_0] n:{index} pts:{index} pts_time:{timestamp}"
            for index, timestamp in enumerate(timestamps)
        )
        return subprocess.CompletedProcess(
            command,
            0,
            stdout="",
            stderr=(
                "Duration: 00:00:08.250, start: 0.000000, bitrate: 100 kb/s\n"
                f"{showinfo_lines}"
            ),
        )

    monkeypatch.setattr(video_frame_extractor.subprocess, "run", fake_run)
    return executable, calls


def test_extracts_scene_and_interval_frames_with_actual_timestamps(
    tmp_path,
    monkeypatch,
):
    _executable, calls = _install_successful_ffmpeg_mock(
        monkeypatch,
        tmp_path,
    )
    media_dir = tmp_path / "media with spaces"
    media_dir.mkdir()
    video_path = media_dir / "demo clip.mp4"
    video_path.write_bytes(b"video")

    samples, duration = extract_timeline_frames(video_path)

    assert duration == 8.25
    assert [sample.timestamp_seconds for sample in samples] == [
        0.0,
        1.0,
        2.0,
        5.1,
        6.0,
        8.15,
    ]
    assert samples[3].sources == ("scene", "interval")
    assert samples[3].scene_score is None
    assert samples[-1].sources == ("end",)
    assert len(calls) == 3
    assert "select=gt(scene\\,0.3)" in calls[0][0][calls[0][0].index("-vf") + 1]
    assert "fps=1/2" in calls[1][0][calls[1][0].index("-vf") + 1]
    assert calls[0][0][calls[0][0].index("-frames:v") + 1] == "71"
    assert calls[1][0][calls[1][0].index("-frames:v") + 1] == "117"
    assert calls[2][0][calls[2][0].index("-ss") + 1] == "8.150000"
    assert calls[2][0][calls[2][0].index("-frames:v") + 1] == "1"
    for command, kwargs in calls:
        assert command[command.index("-i") + 1] == str(video_path.resolve())
        assert command[command.index("-protocol_whitelist") + 1] == "file,pipe"
        assert kwargs["shell"] is False
        assert kwargs["check"] is False
        assert kwargs["timeout"] == 120.0


def test_timeline_frame_limit_defaults_to_120_and_rejects_higher_values(
    monkeypatch,
):
    assert video_frame_extractor._load_settings().max_frames == 120

    monkeypatch.setenv("VIDEO_TIMELINE_MAX_FRAMES", "121")
    with pytest.raises(VideoEvaluationError, match="1~120"):
        video_frame_extractor._load_settings()


def test_reuses_manifest_cache_until_source_file_changes(
    tmp_path,
    monkeypatch,
):
    _executable, calls = _install_successful_ffmpeg_mock(
        monkeypatch,
        tmp_path,
    )
    video_path = tmp_path / "cached.mp4"
    video_path.write_bytes(b"first")

    first_samples, first_duration = extract_timeline_frames(video_path)
    cached_samples, cached_duration = extract_timeline_frames(video_path)

    assert cached_samples == first_samples
    assert cached_duration == first_duration
    assert len(calls) == 3
    manifest_path = tmp_path / "cached_frame_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["extractor_version"] == 3
    assert manifest["source"]["size"] == 5
    assert manifest["frames"][0]["timestamp_seconds"] == 0.0
    assert manifest["coverage"]["end_target_seconds"] == 8.15
    assert manifest["coverage"]["end_frame_selected"] is True
    assert manifest["coverage"]["end_frame_timestamp_seconds"] == 8.15
    assert manifest["coverage"]["last_selected_timestamp_seconds"] == 8.15
    assert manifest["coverage"]["duration_to_last_frame_seconds"] == 0.1

    video_path.write_bytes(b"changed source")
    extract_timeline_frames(video_path)

    assert len(calls) == 6
    updated_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert updated_manifest["source"]["size"] == len(b"changed source")

    monkeypatch.setenv("VIDEO_TIMELINE_INTERVAL_SECONDS", "3")
    extract_timeline_frames(video_path)

    assert len(calls) == 9
    settings_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert settings_manifest["settings"]["interval_seconds"] == 3.0


def test_merge_deduplicates_nearby_frames_and_caps_with_scene_priority(
    tmp_path,
):
    scene_samples = [
        FrameSample(tmp_path / f"scene-{index}.jpg", timestamp, ("scene",))
        for index, timestamp in enumerate((1.1, 4.0, 8.0))
    ]
    interval_samples = [
        FrameSample(
            tmp_path / f"interval-{index}.jpg",
            timestamp,
            ("interval",),
        )
        for index, timestamp in enumerate((0.0, 1.0, 2.0, 6.0, 10.0))
    ]

    merged = _merge_samples(
        scene_samples,
        interval_samples,
        min_gap_seconds=0.25,
        max_frames=3,
    )

    assert [sample.timestamp_seconds for sample in merged] == [1.1, 4.0, 8.0]
    assert merged[0].sources == ("scene", "interval")
    assert all("scene" in sample.sources for sample in merged)


def test_end_frame_wins_nearby_deduplication_and_is_preserved_by_cap(
    tmp_path,
):
    samples = [
        FrameSample(tmp_path / "scene-1.jpg", 1.0, ("scene",)),
        FrameSample(tmp_path / "scene-2.jpg", 4.0, ("scene",)),
        FrameSample(tmp_path / "scene-3.jpg", 8.0, ("scene",)),
        FrameSample(tmp_path / "interval.jpg", 9.8, ("interval",)),
        FrameSample(tmp_path / "end.jpg", 9.9, ("end",)),
    ]

    deduplicated = _deduplicate_samples(samples, min_gap_seconds=0.25)
    capped = _cap_samples(deduplicated, max_frames=3)

    assert [sample.timestamp_seconds for sample in capped] == [1.0, 8.0, 9.9]
    assert capped[-1].path == tmp_path / "end.jpg"
    assert capped[-1].sources == ("interval", "end")


def test_cap_of_one_prefers_end_frame(tmp_path):
    samples = [
        FrameSample(tmp_path / "scene.jpg", 2.0, ("scene",)),
        FrameSample(tmp_path / "end.jpg", 9.9, ("end",)),
    ]

    assert _cap_samples(samples, max_frames=1) == [samples[-1]]


def test_ffmpeg_failure_is_reported_and_does_not_leave_manifest(
    tmp_path,
    monkeypatch,
):
    executable = _make_executable(tmp_path)
    monkeypatch.setenv("VIDEO_FFMPEG_PATH", str(executable))
    video_path = tmp_path / "broken.mp4"
    video_path.write_bytes(b"not a real video")

    def fake_run(command, **_kwargs):
        return subprocess.CompletedProcess(
            command,
            1,
            stdout="",
            stderr="Invalid data found when processing input",
        )

    monkeypatch.setattr(video_frame_extractor.subprocess, "run", fake_run)

    with pytest.raises(
        VideoEvaluationError,
        match="장면 전환 감지",
    ) as exc_info:
        extract_timeline_frames(video_path)

    assert exc_info.value.status_code == 502
    assert not (tmp_path / "broken_frame_manifest.json").exists()


def test_ffmpeg_timeout_removes_partial_frames_and_manifest(
    tmp_path,
    monkeypatch,
):
    executable = _make_executable(tmp_path)
    monkeypatch.setenv("VIDEO_FFMPEG_PATH", str(executable))
    monkeypatch.setenv("VIDEO_FFMPEG_TIMEOUT_SECONDS", "3")
    video_path = tmp_path / "slow.mp4"
    video_path.write_bytes(b"not a real video")

    def fake_run(command, **kwargs):
        output_pattern = Path(command[-1])
        output_pattern.parent.mkdir(parents=True, exist_ok=True)
        (output_pattern.parent / "scene_000001.jpg").write_bytes(b"partial")
        raise subprocess.TimeoutExpired(command, timeout=kwargs["timeout"])

    monkeypatch.setattr(video_frame_extractor.subprocess, "run", fake_run)

    with pytest.raises(VideoEvaluationError, match="timed out") as exc_info:
        extract_timeline_frames(video_path)

    assert exc_info.value.status_code == 504
    assert not list((tmp_path / "slow_timeline_frames").glob("*.jpg"))
    assert not (tmp_path / "slow_frame_manifest.json").exists()
