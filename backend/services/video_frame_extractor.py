from __future__ import annotations

import importlib
import json
import os
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

from services.video_evaluation_pipeline import VideoEvaluationError


EXTRACTOR_VERSION = 3
ALLOWED_SAMPLE_SOURCES = {"scene", "interval", "end"}
_SHOWINFO_TIMESTAMP_RE = re.compile(
    r"\bpts_time:([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)"
)
_DURATION_RE = re.compile(
    r"\bDuration:\s*(\d{1,3}):(\d{2}):(\d{2}(?:\.\d+)?)"
)


@dataclass(frozen=True, slots=True)
class FrameSample:
    path: Path
    timestamp_seconds: float
    sources: tuple[str, ...]
    scene_score: float | None = None

    @property
    def source(self) -> str:
        """Return the primary source for callers that only need one label."""
        return self.sources[0]


@dataclass(frozen=True, slots=True)
class _ExtractionSettings:
    interval_seconds: float
    scene_threshold: float
    max_frames: int
    min_gap_seconds: float
    frame_width: int
    jpeg_quality: int
    timeout_seconds: float


def _read_float_setting(
    name: str,
    default: float,
    *,
    minimum: float,
    maximum: float,
) -> float:
    raw_value = os.getenv(name, "").strip()
    if not raw_value:
        return default
    try:
        value = float(raw_value)
    except ValueError as exc:
        raise VideoEvaluationError(
            f"{name} 설정은 숫자여야 합니다: {raw_value}",
            500,
        ) from exc
    if not minimum <= value <= maximum:
        raise VideoEvaluationError(
            f"{name} 설정은 {minimum:g}~{maximum:g} 범위여야 합니다.",
            500,
        )
    return value


def _read_int_setting(
    name: str,
    default: int,
    *,
    minimum: int,
    maximum: int,
) -> int:
    raw_value = os.getenv(name, "").strip()
    if not raw_value:
        return default
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise VideoEvaluationError(
            f"{name} 설정은 정수여야 합니다: {raw_value}",
            500,
        ) from exc
    if not minimum <= value <= maximum:
        raise VideoEvaluationError(
            f"{name} 설정은 {minimum}~{maximum} 범위여야 합니다.",
            500,
        )
    return value


def _load_settings() -> _ExtractionSettings:
    return _ExtractionSettings(
        interval_seconds=_read_float_setting(
            "VIDEO_TIMELINE_INTERVAL_SECONDS",
            2.0,
            minimum=0.25,
            maximum=300.0,
        ),
        scene_threshold=_read_float_setting(
            "VIDEO_TIMELINE_SCENE_THRESHOLD",
            0.3,
            minimum=0.01,
            maximum=1.0,
        ),
        max_frames=_read_int_setting(
            "VIDEO_TIMELINE_MAX_FRAMES",
            120,
            minimum=1,
            maximum=120,
        ),
        min_gap_seconds=_read_float_setting(
            "VIDEO_TIMELINE_MIN_GAP_SECONDS",
            0.5,
            minimum=0.0,
            maximum=30.0,
        ),
        frame_width=_read_int_setting(
            "VIDEO_TIMELINE_FRAME_WIDTH",
            1280,
            minimum=160,
            maximum=4096,
        ),
        jpeg_quality=_read_int_setting(
            "VIDEO_TIMELINE_JPEG_QUALITY",
            3,
            minimum=2,
            maximum=31,
        ),
        timeout_seconds=_read_float_setting(
            "VIDEO_FFMPEG_TIMEOUT_SECONDS",
            120.0,
            minimum=1.0,
            maximum=1800.0,
        ),
    )


def _resolve_configured_executable(value: str) -> str | None:
    expanded = os.path.expandvars(os.path.expanduser(value.strip()))
    candidate = Path(expanded)
    if candidate.is_file():
        return str(candidate.resolve())
    located = shutil.which(expanded)
    return str(Path(located).resolve()) if located else None


def _resolve_local_imageio_ffmpeg_executable() -> str | None:
    backend_dir = Path(__file__).resolve().parents[1]
    candidates = [
        backend_dir / ".venv" / "Lib" / "site-packages" / "imageio_ffmpeg" / "binaries",
        *(
            backend_dir.glob(
                ".venv/lib/python*/site-packages/imageio_ffmpeg/binaries"
            )
        ),
    ]
    executable_names = (
        ["ffmpeg*.exe"]
        if os.name == "nt"
        else ["ffmpeg-*", "ffmpeg"]
    )
    for binary_dir in candidates:
        if not binary_dir.is_dir():
            continue
        for pattern in executable_names:
            for executable in sorted(binary_dir.glob(pattern)):
                if executable.is_file():
                    return str(executable.resolve())
    return None


def resolve_ffmpeg_executable() -> str:
    invalid_configurations: list[str] = []
    for variable_name in (
        "VIDEO_FFMPEG_PATH",
        "FFMPEG_PATH",
        "IMAGEIO_FFMPEG_EXE",
    ):
        configured_value = os.getenv(variable_name, "").strip()
        if not configured_value:
            continue
        executable = _resolve_configured_executable(configured_value)
        if executable:
            return executable
        invalid_configurations.append(f"{variable_name}={configured_value}")

    system_executable = shutil.which("ffmpeg")
    if system_executable:
        return str(Path(system_executable).resolve())

    try:
        imageio_ffmpeg = importlib.import_module("imageio_ffmpeg")
        bundled_executable = imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, AttributeError, RuntimeError, OSError):
        bundled_executable = ""

    if bundled_executable:
        executable = _resolve_configured_executable(str(bundled_executable))
        if executable:
            return executable

    local_bundled_executable = _resolve_local_imageio_ffmpeg_executable()
    if local_bundled_executable:
        return local_bundled_executable

    configuration_note = (
        f" 확인되지 않은 설정: {', '.join(invalid_configurations)}."
        if invalid_configurations
        else ""
    )
    raise VideoEvaluationError(
        "FFmpeg 실행 파일을 찾을 수 없습니다. imageio-ffmpeg를 설치하거나 "
        "VIDEO_FFMPEG_PATH에 FFmpeg 실행 파일 경로를 지정해 주세요."
        f"{configuration_note}",
        500,
    )


def _parse_showinfo_timestamps(stderr_text: str) -> list[float]:
    return [
        round(float(match.group(1)), 6)
        for match in _SHOWINFO_TIMESTAMP_RE.finditer(stderr_text)
    ]


def _parse_duration(stderr_text: str) -> float | None:
    match = _DURATION_RE.search(stderr_text)
    if not match:
        return None
    hours, minutes, seconds = match.groups()
    return round(
        int(hours) * 3600 + int(minutes) * 60 + float(seconds),
        6,
    )


def _stderr_summary(stderr_text: str) -> str:
    meaningful_lines = [line.strip() for line in stderr_text.splitlines() if line.strip()]
    if not meaningful_lines:
        return "상세 오류 메시지가 없습니다."
    return " / ".join(meaningful_lines[-3:])[:1000]


def _run_ffmpeg(
    command: list[str],
    pass_name: str,
    timeout_seconds: float | None = None,
) -> str:
    if timeout_seconds is None:
        timeout_seconds = _read_float_setting(
            "VIDEO_FFMPEG_TIMEOUT_SECONDS",
            120.0,
            minimum=1.0,
            maximum=1800.0,
        )
    try:
        completed = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            shell=False,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise VideoEvaluationError(
            f"FFmpeg {pass_name} timed out after {timeout_seconds:g} seconds.",
            504,
        ) from exc
    except OSError as exc:
        raise VideoEvaluationError(
            f"FFmpeg {pass_name} 실행에 실패했습니다: {exc}",
            500,
        ) from exc

    if completed.returncode != 0:
        raise VideoEvaluationError(
            f"FFmpeg {pass_name}에 실패했습니다. "
            f"{_stderr_summary(completed.stderr or '')}",
            502,
        )
    return completed.stderr or ""


def _scale_filter(frame_width: int) -> str:
    return f"scale='min({frame_width},iw)':-2"


def _scene_pass_frame_limit(max_frames: int) -> int:
    """Reserve periodic and end-frame coverage within the total frame budget."""
    if max_frames <= 2:
        return 1
    return max(1, min(max_frames - 2, int((max_frames - 1) * 0.6)))


def _effective_interval_seconds(
    configured_seconds: float,
    duration_seconds: float | None,
    frame_limit: int,
) -> float:
    if duration_seconds is None or duration_seconds <= 0 or frame_limit <= 0:
        return configured_seconds
    return max(configured_seconds, duration_seconds / frame_limit)


def _scene_command(
    ffmpeg_executable: str,
    video_path: Path,
    frame_dir: Path,
    settings: _ExtractionSettings,
    frame_limit: int,
) -> list[str]:
    scene_filter = (
        f"select=gt(scene\\,{settings.scene_threshold:g}),"
        f"{_scale_filter(settings.frame_width)},showinfo"
    )
    return [
        ffmpeg_executable,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        str(video_path),
        "-an",
        "-vf",
        scene_filter,
        "-fps_mode",
        "vfr",
        "-frames:v",
        str(frame_limit),
        "-q:v",
        str(settings.jpeg_quality),
        str(frame_dir / "scene_%06d.jpg"),
    ]


def _interval_command(
    ffmpeg_executable: str,
    video_path: Path,
    frame_dir: Path,
    settings: _ExtractionSettings,
    frame_limit: int,
    interval_seconds: float,
) -> list[str]:
    interval_filter = (
        f"fps=1/{interval_seconds:g},"
        f"{_scale_filter(settings.frame_width)},showinfo"
    )
    return [
        ffmpeg_executable,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        str(video_path),
        "-an",
        "-vf",
        interval_filter,
        "-fps_mode",
        "vfr",
        "-frames:v",
        str(frame_limit),
        "-q:v",
        str(settings.jpeg_quality),
        str(frame_dir / "interval_%06d.jpg"),
    ]


def _end_command(
    ffmpeg_executable: str,
    video_path: Path,
    frame_dir: Path,
    settings: _ExtractionSettings,
    target_seconds: float,
) -> list[str]:
    return [
        ffmpeg_executable,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-ss",
        f"{target_seconds:.6f}",
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        str(video_path),
        "-an",
        "-frames:v",
        "1",
        "-vf",
        _scale_filter(settings.frame_width),
        "-q:v",
        str(settings.jpeg_quality),
        str(frame_dir / "end_%06d.jpg"),
    ]


def _samples_from_pass(
    frame_dir: Path,
    filename_prefix: str,
    source: str,
    stderr_text: str,
) -> list[FrameSample]:
    frame_paths = sorted(frame_dir.glob(f"{filename_prefix}_*.jpg"))
    timestamps = _parse_showinfo_timestamps(stderr_text)
    if len(frame_paths) != len(timestamps):
        raise VideoEvaluationError(
            f"FFmpeg {source} 프레임 수({len(frame_paths)})와 "
            f"타임스탬프 수({len(timestamps)})가 일치하지 않습니다.",
            502,
        )
    return [
        FrameSample(
            path=path,
            timestamp_seconds=max(0.0, timestamp),
            sources=(source,),
        )
        for path, timestamp in zip(frame_paths, timestamps, strict=True)
    ]


def _end_sample_from_pass(
    frame_dir: Path,
    target_seconds: float,
) -> FrameSample:
    frame_paths = sorted(frame_dir.glob("end_*.jpg"))
    if len(frame_paths) != 1:
        raise VideoEvaluationError(
            "FFmpeg 영상 끝 프레임 추출 결과가 정확히 1장이 아닙니다. "
            f"(결과: {len(frame_paths)}장)",
            502,
        )
    return FrameSample(
        path=frame_paths[0],
        timestamp_seconds=max(0.0, target_seconds),
        sources=("end",),
    )


def _ordered_sources(sources: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        source
        for source in ("scene", "interval", "end")
        if source in sources
    )


def _deduplicate_samples(
    samples: list[FrameSample],
    min_gap_seconds: float,
) -> list[FrameSample]:
    selected: list[FrameSample] = []
    for sample in sorted(samples, key=lambda item: item.timestamp_seconds):
        if not selected:
            selected.append(sample)
            continue

        previous = selected[-1]
        if sample.timestamp_seconds - previous.timestamp_seconds > min_gap_seconds:
            selected.append(sample)
            continue

        combined_sources = _ordered_sources(
            tuple(dict.fromkeys((*previous.sources, *sample.sources)))
        )
        if "end" in previous.sources:
            selected[-1] = FrameSample(
                path=previous.path,
                timestamp_seconds=previous.timestamp_seconds,
                sources=combined_sources,
                scene_score=previous.scene_score,
            )
        elif "end" in sample.sources:
            selected[-1] = FrameSample(
                path=sample.path,
                timestamp_seconds=sample.timestamp_seconds,
                sources=combined_sources,
                scene_score=sample.scene_score,
            )
        elif "scene" in sample.sources and "scene" not in previous.sources:
            selected[-1] = FrameSample(
                path=sample.path,
                timestamp_seconds=sample.timestamp_seconds,
                sources=combined_sources,
                scene_score=sample.scene_score,
            )
        elif combined_sources != previous.sources:
            selected[-1] = FrameSample(
                path=previous.path,
                timestamp_seconds=previous.timestamp_seconds,
                sources=combined_sources,
                scene_score=previous.scene_score,
            )
    return selected


def _evenly_spaced_samples(
    samples: list[FrameSample],
    limit: int,
) -> list[FrameSample]:
    if len(samples) <= limit:
        return list(samples)
    if limit == 1:
        return [samples[len(samples) // 2]]
    indexes = [
        round(index * (len(samples) - 1) / (limit - 1))
        for index in range(limit)
    ]
    return [samples[index] for index in indexes]


def _cap_samples(
    samples: list[FrameSample],
    max_frames: int,
) -> list[FrameSample]:
    if len(samples) <= max_frames:
        return sorted(samples, key=lambda item: item.timestamp_seconds)

    end_samples = [
        sample for sample in samples if "end" in sample.sources
    ]
    end_sample = (
        max(end_samples, key=lambda item: item.timestamp_seconds)
        if end_samples
        else None
    )
    if end_sample is not None:
        if max_frames == 1:
            return [end_sample]
        non_end_samples = [
            sample for sample in samples if sample is not end_sample
        ]
        selected = _cap_samples(non_end_samples, max_frames - 1)
        return sorted(
            [*selected, end_sample],
            key=lambda item: item.timestamp_seconds,
        )

    scene_samples = [
        sample for sample in samples if "scene" in sample.sources
    ]
    if len(scene_samples) >= max_frames:
        return _evenly_spaced_samples(scene_samples, max_frames)

    selected = list(scene_samples)
    interval_candidates = [
        sample for sample in samples if "scene" not in sample.sources
    ]
    while interval_candidates and len(selected) < max_frames:
        if not selected:
            selected.append(interval_candidates.pop(0))
            continue
        next_sample = max(
            interval_candidates,
            key=lambda candidate: (
                min(
                    abs(candidate.timestamp_seconds - existing.timestamp_seconds)
                    for existing in selected
                ),
                -candidate.timestamp_seconds,
            ),
        )
        selected.append(next_sample)
        interval_candidates.remove(next_sample)

    return sorted(selected, key=lambda item: item.timestamp_seconds)


def _merge_samples(
    scene_samples: list[FrameSample],
    interval_samples: list[FrameSample],
    *,
    min_gap_seconds: float,
    max_frames: int,
) -> list[FrameSample]:
    deduplicated = _deduplicate_samples(
        [*scene_samples, *interval_samples],
        min_gap_seconds,
    )
    return _cap_samples(deduplicated, max_frames)


def _source_fingerprint(video_path: Path) -> dict[str, int]:
    stat = video_path.stat()
    return {
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def _read_cached_result(
    manifest_path: Path,
    frame_dir: Path,
    *,
    source_fingerprint: dict[str, int],
    settings: _ExtractionSettings,
) -> tuple[list[FrameSample], float | None] | None:
    if not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None

    if manifest.get("extractor_version") != EXTRACTOR_VERSION:
        return None
    if manifest.get("source") != source_fingerprint:
        return None
    if manifest.get("settings") != asdict(settings):
        return None

    raw_frames = manifest.get("frames")
    if not isinstance(raw_frames, list):
        return None

    samples: list[FrameSample] = []
    for raw_frame in raw_frames:
        if not isinstance(raw_frame, dict):
            return None
        filename = raw_frame.get("filename")
        sources = raw_frame.get("sources")
        timestamp = raw_frame.get("timestamp_seconds")
        scene_score = raw_frame.get("scene_score")
        if (
            not isinstance(filename, str)
            or Path(filename).name != filename
            or not isinstance(sources, list)
            or not sources
            or any(source not in ALLOWED_SAMPLE_SOURCES for source in sources)
            or not isinstance(timestamp, (int, float))
            or (
                scene_score is not None
                and not isinstance(scene_score, (int, float))
            )
        ):
            return None
        frame_path = frame_dir / filename
        if not frame_path.is_file():
            return None
        samples.append(
            FrameSample(
                path=frame_path,
                timestamp_seconds=float(timestamp),
                sources=tuple(dict.fromkeys(sources)),
                scene_score=(
                    float(scene_score)
                    if scene_score is not None
                    else None
                ),
            )
        )

    raw_duration = manifest.get("duration_seconds")
    if raw_duration is not None and not isinstance(raw_duration, (int, float)):
        return None
    duration = float(raw_duration) if raw_duration is not None else None
    return samples, duration


def _write_manifest(
    manifest_path: Path,
    *,
    source_fingerprint: dict[str, int],
    settings: _ExtractionSettings,
    samples: list[FrameSample],
    duration_seconds: float | None,
    candidate_count: int,
    end_target_seconds: float | None,
    effective_interval_seconds: float,
    scene_pass_limit: int,
    interval_pass_limit: int,
) -> None:
    end_samples = [
        sample for sample in samples if "end" in sample.sources
    ]
    selected_end_sample = (
        max(end_samples, key=lambda item: item.timestamp_seconds)
        if end_samples
        else None
    )
    last_selected_timestamp = (
        max(sample.timestamp_seconds for sample in samples)
        if samples
        else None
    )
    manifest = {
        "extractor_version": EXTRACTOR_VERSION,
        "source": source_fingerprint,
        "settings": asdict(settings),
        "duration_seconds": duration_seconds,
        "coverage": {
            "interval_seconds": settings.interval_seconds,
            "effective_interval_seconds": effective_interval_seconds,
            "scene_pass_limit": scene_pass_limit,
            "interval_pass_limit": interval_pass_limit,
            "scene_threshold": settings.scene_threshold,
            "min_gap_seconds": settings.min_gap_seconds,
            "max_frames": settings.max_frames,
            "candidate_count": candidate_count,
            "selected_frame_count": len(samples),
            "capped": candidate_count > len(samples),
            "end_target_seconds": end_target_seconds,
            "end_frame_selected": selected_end_sample is not None,
            "end_frame_timestamp_seconds": (
                selected_end_sample.timestamp_seconds
                if selected_end_sample is not None
                else None
            ),
            "last_selected_timestamp_seconds": last_selected_timestamp,
            "duration_to_last_frame_seconds": (
                round(
                    max(0.0, duration_seconds - last_selected_timestamp),
                    6,
                )
                if (
                    duration_seconds is not None
                    and last_selected_timestamp is not None
                )
                else None
            ),
        },
        "frames": [
            {
                "filename": sample.path.name,
                "timestamp_seconds": sample.timestamp_seconds,
                "sources": list(sample.sources),
                "scene_score": sample.scene_score,
            }
            for sample in samples
        ],
    }
    temporary_path = manifest_path.with_suffix(".tmp")
    temporary_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary_path.replace(manifest_path)


def _remove_unselected_frames(
    frame_dir: Path,
    selected_samples: list[FrameSample],
) -> None:
    selected_paths = {sample.path for sample in selected_samples}
    for pattern in ("scene_*.jpg", "interval_*.jpg", "end_*.jpg"):
        for frame_path in frame_dir.glob(pattern):
            if frame_path.is_file() and frame_path not in selected_paths:
                frame_path.unlink()


def _clear_generated_cache(frame_dir: Path, manifest_path: Path) -> None:
    for pattern in ("scene_*.jpg", "interval_*.jpg", "end_*.jpg"):
        for frame_path in frame_dir.glob(pattern):
            if frame_path.is_file():
                frame_path.unlink()
    for candidate in (manifest_path, manifest_path.with_suffix(".tmp")):
        if candidate.is_file():
            candidate.unlink()


def extract_timeline_frames(
    video_path: str | Path,
) -> tuple[list[FrameSample], float | None]:
    resolved_video_path = Path(video_path).expanduser().resolve()
    if not resolved_video_path.is_file():
        raise VideoEvaluationError(
            "타임라인 프레임을 추출할 MP4 파일을 찾을 수 없습니다.",
            404,
        )

    settings = _load_settings()
    source_fingerprint = _source_fingerprint(resolved_video_path)
    frame_dir = (
        resolved_video_path.parent
        / f"{resolved_video_path.stem}_timeline_frames"
    )
    manifest_path = (
        resolved_video_path.parent
        / f"{resolved_video_path.stem}_frame_manifest.json"
    )

    cached_result = _read_cached_result(
        manifest_path,
        frame_dir,
        source_fingerprint=source_fingerprint,
        settings=settings,
    )
    if cached_result is not None:
        return cached_result

    ffmpeg_executable = resolve_ffmpeg_executable()
    frame_dir.mkdir(parents=True, exist_ok=True)
    _clear_generated_cache(frame_dir, manifest_path)

    scene_pass_limit = _scene_pass_frame_limit(settings.max_frames)
    interval_pass_limit = 1
    effective_interval_seconds = settings.interval_seconds
    try:
        scene_stderr = _run_ffmpeg(
            _scene_command(
                ffmpeg_executable,
                resolved_video_path,
                frame_dir,
                settings,
                scene_pass_limit,
            ),
            "장면 전환 감지",
            settings.timeout_seconds,
        )
        scene_samples = _samples_from_pass(
            frame_dir,
            "scene",
            "scene",
            scene_stderr,
        )
        duration_seconds = _parse_duration(scene_stderr)
        interval_pass_limit = max(
            1,
            settings.max_frames - 1 - len(scene_samples),
        )
        effective_interval_seconds = _effective_interval_seconds(
            settings.interval_seconds,
            duration_seconds,
            interval_pass_limit,
        )
        interval_stderr = _run_ffmpeg(
            _interval_command(
                ffmpeg_executable,
                resolved_video_path,
                frame_dir,
                settings,
                interval_pass_limit,
                effective_interval_seconds,
            ),
            "주기 프레임 추출",
            settings.timeout_seconds,
        )
        interval_samples = _samples_from_pass(
            frame_dir,
            "interval",
            "interval",
            interval_stderr,
        )
        if duration_seconds is None:
            duration_seconds = _parse_duration(interval_stderr)
        end_target_seconds = (
            round(max(0.0, duration_seconds - 0.1), 6)
            if duration_seconds is not None
            else None
        )
        end_samples: list[FrameSample] = []
        if end_target_seconds is not None:
            _run_ffmpeg(
                _end_command(
                    ffmpeg_executable,
                    resolved_video_path,
                    frame_dir,
                    settings,
                    end_target_seconds,
                ),
                "영상 끝 프레임 추출",
                settings.timeout_seconds,
            )
            end_samples.append(
                _end_sample_from_pass(frame_dir, end_target_seconds)
            )
        candidates = _deduplicate_samples(
            [*scene_samples, *interval_samples, *end_samples],
            settings.min_gap_seconds,
        )
        samples = _cap_samples(candidates, settings.max_frames)
        if not samples:
            raise VideoEvaluationError(
                "FFmpeg가 평가할 영상 프레임을 추출하지 못했습니다.",
                422,
            )
        _remove_unselected_frames(frame_dir, samples)

        _write_manifest(
            manifest_path,
            source_fingerprint=source_fingerprint,
            settings=settings,
            samples=samples,
            duration_seconds=duration_seconds,
            candidate_count=len(candidates),
            end_target_seconds=end_target_seconds,
            effective_interval_seconds=effective_interval_seconds,
            scene_pass_limit=scene_pass_limit,
            interval_pass_limit=interval_pass_limit,
        )
        return samples, duration_seconds
    except Exception:
        _clear_generated_cache(frame_dir, manifest_path)
        raise
