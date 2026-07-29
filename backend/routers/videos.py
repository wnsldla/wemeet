import csv
import io
import json
import math
import os
import re
import subprocess
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

import models
import schemas
from database import get_db
from services.scoring import calculate_score
from services.video_analyzer import analyze_video
from services.video_evidence_extractor import enrich_video_evidence
from services.video_evaluation_pipeline import VideoEvaluationError
from services.video_frame_extractor import resolve_ffmpeg_executable


router = APIRouter(tags=["videos"])
BACKEND_DIR = Path(__file__).resolve().parents[1]
UPLOAD_DIR = Path(__file__).resolve().parents[1] / "uploads" / "videos"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_VIDEO_FRAMES = 5
ALLOWED_FRAME_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_VIDEO_SUFFIXES = {".mp4"}
DEFAULT_MAX_VIDEO_UPLOAD_BYTES = 500 * 1024 * 1024
DEFAULT_MAX_VIDEO_FRAME_UPLOAD_BYTES = 5 * 1024 * 1024
DEFAULT_MAX_VIDEO_DURATION_SECONDS = 600.0
DEFAULT_VIDEO_UPLOAD_PROBE_TIMEOUT_SECONDS = 60.0
UPLOAD_COPY_CHUNK_BYTES = 1024 * 1024
MAX_VIDEO_FRAME_PIXELS = 40_000_000
_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_MP4_BRANDS = {
    b"avc1",
    b"cmfc",
    b"cmfs",
    b"dash",
    b"F4A ",
    b"F4V ",
    b"hev1",
    b"hvc1",
    b"isom",
    b"M4A ",
    b"M4B ",
    b"M4P ",
    b"M4V ",
    b"MSNV",
}
VERDICT_LABELS = {
    "pass": "통과",
    "revision_request": "수정 요청",
    "fail": "반려",
    "human_review": "사람 검수 필요",
}


def _positive_number_from_env(
    variable_name: str,
    default: float,
    *,
    integer: bool = False,
) -> float | int:
    raw_value = os.getenv(variable_name, "").strip()
    if not raw_value:
        return int(default) if integer else default
    try:
        value = int(raw_value) if integer else float(raw_value)
    except ValueError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"{variable_name} 설정은 0보다 큰 숫자여야 합니다.",
        ) from exc
    if not math.isfinite(float(value)) or value <= 0:
        raise HTTPException(
            status_code=500,
            detail=f"{variable_name} 설정은 0보다 큰 유한한 숫자여야 합니다.",
        )
    return value


def _max_video_upload_bytes() -> int:
    return int(
        _positive_number_from_env(
            "VIDEO_MAX_UPLOAD_BYTES",
            DEFAULT_MAX_VIDEO_UPLOAD_BYTES,
            integer=True,
        )
    )


def _max_video_frame_upload_bytes() -> int:
    return int(
        _positive_number_from_env(
            "VIDEO_MAX_FRAME_UPLOAD_BYTES",
            DEFAULT_MAX_VIDEO_FRAME_UPLOAD_BYTES,
            integer=True,
        )
    )


def _max_video_duration_seconds() -> float:
    return float(
        _positive_number_from_env(
            "VIDEO_MAX_DURATION_SECONDS",
            DEFAULT_MAX_VIDEO_DURATION_SECONDS,
        )
    )


def _upload_probe_timeout_seconds() -> float:
    return float(
        _positive_number_from_env(
            "VIDEO_UPLOAD_PROBE_TIMEOUT_SECONDS",
            DEFAULT_VIDEO_UPLOAD_PROBE_TIMEOUT_SECONDS,
        )
    )


def _copy_upload_with_limit(
    upload: UploadFile,
    destination: Path,
    max_bytes: int,
    *,
    content_label: str = "영상 파일",
) -> int:
    total_bytes = 0
    with destination.open("wb") as output:
        while True:
            chunk = upload.file.read(UPLOAD_COPY_CHUNK_BYTES)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=(
                        f"{content_label}이(가) 허용된 최대 크기를 초과했습니다. "
                        f"현재 제한은 {max_bytes / (1024 * 1024):g}MB입니다."
                    ),
                )
            output.write(chunk)
    if total_bytes == 0:
        raise HTTPException(
            status_code=422,
            detail=f"빈 {content_label}은(는) 업로드할 수 없습니다.",
        )
    return total_bytes


def _sniff_frame_format(frame_bytes: bytes) -> str | None:
    if (
        len(frame_bytes) >= 4
        and frame_bytes.startswith(b"\xff\xd8\xff")
        and frame_bytes.endswith(b"\xff\xd9")
    ):
        return "jpeg"
    if (
        len(frame_bytes) >= 24
        and frame_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        and frame_bytes[12:16] == b"IHDR"
        and frame_bytes.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82")
    ):
        return "png"
    if (
        len(frame_bytes) >= 12
        and frame_bytes[:4] == b"RIFF"
        and frame_bytes[8:12] == b"WEBP"
        and int.from_bytes(frame_bytes[4:8], "little") + 8 == len(frame_bytes)
    ):
        return "webp"
    return None


def _validate_uploaded_frame(frame_path: Path, expected_suffix: str) -> None:
    frame_bytes = frame_path.read_bytes()
    detected_format = _sniff_frame_format(frame_bytes)
    allowed_suffixes = {
        "jpeg": {".jpg", ".jpeg"},
        "png": {".png"},
        "webp": {".webp"},
    }
    if (
        detected_format is None
        or expected_suffix not in allowed_suffixes[detected_format]
    ):
        raise HTTPException(
            status_code=422,
            detail=(
                "대표 프레임의 실제 이미지 형식이 파일 확장자와 일치하지 않거나 "
                "손상되었습니다."
            ),
        )

    try:
        from PIL import Image
    except ImportError:
        # The signature and structural end marker are still checked above.
        # Pillow is included in requirements.txt and performs a deeper decode
        # verification in normal deployments.
        return

    try:
        with Image.open(frame_path) as image:
            decoded_format = str(image.format or "").casefold()
            width, height = image.size
            if (
                width <= 0
                or height <= 0
                or width * height > MAX_VIDEO_FRAME_PIXELS
            ):
                raise ValueError("invalid or excessive image dimensions")
            image.verify()
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail="대표 프레임 이미지가 손상되었거나 안전하게 해석할 수 없습니다.",
        ) from exc

    if decoded_format == "jpg":
        decoded_format = "jpeg"
    if decoded_format != detected_format:
        raise HTTPException(
            status_code=422,
            detail="대표 프레임의 실제 이미지 형식이 파일 확장자와 일치하지 않습니다.",
        )


def _is_mp4_brand(brand: bytes) -> bool:
    return (
        brand in _MP4_BRANDS
        or brand[:3].lower() == b"iso"
        or brand[:3].lower() == b"mp4"
    )


def _validate_mp4_container_header(video_path: Path) -> None:
    with video_path.open("rb") as source:
        header = source.read(4096)
    if len(header) < 16 or header[4:8] != b"ftyp":
        raise HTTPException(
            status_code=422,
            detail="업로드한 파일이 실제 MP4 컨테이너가 아닙니다.",
        )

    box_size = int.from_bytes(header[:4], "big")
    payload_offset = 8
    if box_size == 1:
        if len(header) < 24:
            raise HTTPException(
                status_code=422,
                detail="MP4 컨테이너 헤더가 손상되었습니다.",
            )
        box_size = int.from_bytes(header[8:16], "big")
        payload_offset = 16
    if box_size == 0:
        box_size = len(header)
    if box_size < payload_offset + 8 or box_size > video_path.stat().st_size:
        raise HTTPException(
            status_code=422,
            detail="MP4 컨테이너 헤더가 손상되었습니다.",
        )

    available_box_size = min(box_size, len(header))
    major_brand = header[payload_offset : payload_offset + 4]
    compatible_brands = [
        header[index : index + 4]
        for index in range(payload_offset + 8, available_box_size, 4)
        if len(header[index : index + 4]) == 4
    ]
    if not any(_is_mp4_brand(brand) for brand in [major_brand, *compatible_brands]):
        raise HTTPException(
            status_code=422,
            detail="MP4가 아닌 ISO 미디어 컨테이너는 업로드할 수 없습니다.",
        )


def _parse_ffmpeg_duration(stderr_text: str) -> float | None:
    match = _DURATION_RE.search(stderr_text)
    if match is None:
        return None
    hours, minutes, seconds = match.groups()
    duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    return duration if math.isfinite(duration) and duration >= 0 else None


def _inspect_uploaded_mp4(video_path: Path) -> float:
    _validate_mp4_container_header(video_path)
    try:
        ffmpeg_executable = resolve_ffmpeg_executable()
    except VideoEvaluationError as exc:
        raise HTTPException(status_code=503, detail=exc.detail) from exc

    command = [
        ffmpeg_executable,
        "-hide_banner",
        "-nostdin",
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        str(video_path),
        "-map",
        "0:v:0",
        "-frames:v",
        "1",
        "-f",
        "null",
        "-",
    ]
    try:
        completed = subprocess.run(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            shell=False,
            timeout=_upload_probe_timeout_seconds(),
        )
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(
            status_code=422,
            detail="제한 시간 안에 영상 파일을 검사하지 못했습니다.",
        ) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"영상 검사 도구를 실행하지 못했습니다: {exc}",
        ) from exc

    if completed.returncode != 0:
        raise HTTPException(
            status_code=422,
            detail="영상 스트림을 읽을 수 없거나 MP4 파일이 손상되었습니다.",
        )
    duration = _parse_ffmpeg_duration(completed.stderr or "")
    if duration is None or duration <= 0:
        raise HTTPException(
            status_code=422,
            detail="영상의 실제 재생시간을 확인할 수 없습니다.",
        )
    return duration


def _stored_file_path(destination: Path) -> str:
    try:
        display_path = destination.relative_to(BACKEND_DIR)
    except ValueError:
        display_path = destination
    return str(display_path).replace("\\", "/")


def _resolved_video_path(stored_path: str) -> Path:
    path = Path(stored_path)
    return path.resolve() if path.is_absolute() else (BACKEND_DIR / path).resolve()


def _frame_evidence_path(video: models.Video) -> Path:
    video_path = _resolved_video_path(video.file_path)
    return video_path.parent / f"{video_path.stem}_frame_evidence.json"


def _delete_video_files(stored_path: str) -> None:
    candidate = _resolved_video_path(stored_path)
    for frame_path in candidate.parent.glob(f"{candidate.stem}_frame_*"):
        if frame_path.is_file():
            frame_path.unlink(missing_ok=True)
    timeline_dir = candidate.parent / f"{candidate.stem}_timeline_frames"
    if timeline_dir.is_dir() and not timeline_dir.is_symlink():
        for frame_path in timeline_dir.iterdir():
            if (
                frame_path.is_file()
                and frame_path.suffix.lower() in {".jpg", ".jpeg"}
                and frame_path.name.startswith(("scene_", "interval_", "end_"))
            ):
                frame_path.unlink(missing_ok=True)
        try:
            timeline_dir.rmdir()
        except OSError:
            # Unknown files are deliberately preserved instead of recursively
            # deleting a directory that this service does not fully own.
            pass
    candidate.unlink(missing_ok=True)


def _write_failed_frame_evidence(
    db: Session,
    video_id: int,
    error_detail: str,
    *,
    preserve_existing: bool,
) -> None:
    video = db.get(models.Video, video_id)
    if video is None:
        return
    evidence_path = _frame_evidence_path(video)
    if preserve_existing and evidence_path.is_file():
        return
    payload = {
        "analysis_mode": "ffmpeg_timeline_hcx005_batches",
        "analysis_status": "failed",
        "frame_count": 0,
        "analyzed_frame_count": 0,
        "frames": [],
        "batch_summaries": [],
        "batch_errors": [{"error": error_detail}],
        "uncertainties": ["VIDEO_EVALUATION_FAILED"],
    }
    try:
        evidence_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError:
        # The database failure result is more important than an optional
        # diagnostic sidecar. Download code still returns the saved item rows.
        pass


def _save_failed_evaluation(
    db: Session,
    video_id: int,
    items: list[models.GuidelineItem],
    error_detail: str,
    *,
    preserve_frame_analysis: bool = False,
) -> dict:
    _write_failed_frame_evidence(
        db,
        video_id,
        error_detail,
        preserve_existing=preserve_frame_analysis,
    )
    db.execute(delete(models.ItemResult).where(models.ItemResult.video_id == video_id))
    db.execute(delete(models.VideoResult).where(models.VideoResult.video_id == video_id))
    db.flush()

    item_results: list[models.ItemResult] = []
    for item in items:
        item_result = models.ItemResult(
            video_id=video_id,
            guideline_item_id=item.id,
            status="HUMAN_REVIEW",
            is_approved=False,
            score_awarded=0.0,
            evidence_text=(
                "영상 자동 평가가 완료되지 않아 이 항목을 사람 검수로 전환했습니다. "
                f"실패 사유: {error_detail}"
            ),
            rejection_reason_code="VIDEO_EVALUATION_FAILED",
            needs_human_review=True,
            confidence=0.0,
        )
        db.add(item_result)
        item_results.append(item_result)
    db.flush()

    score = calculate_score(items, item_results) if items else None
    db.add(
        models.VideoResult(
            video_id=video_id,
            required_max=score.required_max if score else 0.0,
            required_completion_rate=score.required_completion_rate if score else 0.0,
            score=score.score if score else 0.0,
            final_verdict="human_review",
            main_rejection_reason_codes=json.dumps(
                ["VIDEO_EVALUATION_FAILED"],
                ensure_ascii=False,
            ),
            summary_text=(
                "영상 자동 평가에 실패했습니다. 실패 사유를 확인한 뒤 "
                "다운로드한 JSON과 원본 영상을 함께 검토해 주세요."
            ),
            evaluation_status="failed",
            evaluation_error=error_detail,
        )
    )
    db.commit()

    from routers.results import build_result_response

    return build_result_response(video_id, db)


def _save_successful_evaluation(
    db: Session,
    video_id: int,
    items: list[models.GuidelineItem],
    evaluation_outcomes: list,
) -> dict:
    item_results: list[models.ItemResult] = []
    for item, outcome in evaluation_outcomes:
        item_result = models.ItemResult(
            video_id=video_id,
            guideline_item_id=item.id,
            status=outcome.status,
            is_approved=outcome.is_approved,
            score_awarded=outcome.score_awarded,
            evidence_text=outcome.evidence_text,
            rejection_reason_code=outcome.rejection_reason_code,
            needs_human_review=outcome.needs_human_review,
            confidence=outcome.confidence,
        )
        db.add(item_result)
        item_results.append(item_result)
    db.flush()

    score = calculate_score(items, item_results)
    db.add(
        models.VideoResult(
            video_id=video_id,
            required_max=score.required_max,
            required_completion_rate=score.required_completion_rate,
            score=score.score,
            final_verdict=score.final_verdict,
            main_rejection_reason_codes=json.dumps(
                score.main_rejection_reason_codes,
                ensure_ascii=False,
            ),
            summary_text=score.summary_text,
            evaluation_status="success",
            evaluation_error="",
        )
    )
    db.commit()

    from routers.results import build_result_response

    return build_result_response(video_id, db)


@router.post(
    "/campaigns/{campaign_id}/videos",
    response_model=schemas.VideoRead,
    status_code=status.HTTP_201_CREATED,
)
def upload_video(
    campaign_id: int,
    file: UploadFile = File(...),
    frames: list[UploadFile] | None = File(None),
    duration_seconds: float | None = Form(None),
    caption_text: str = Form(""),
    transcript_text: str = Form(""),
    ocr_text: str = Form(""),
    detected_objects_text: str = Form(""),
    db: Session = Depends(get_db),
):
    if db.get(models.Campaign, campaign_id) is None:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")
    if not file.filename:
        raise HTTPException(status_code=422, detail="영상 파일명이 없습니다.")
    if duration_seconds is not None and (
        not math.isfinite(duration_seconds) or duration_seconds < 0
    ):
        raise HTTPException(
            status_code=422,
            detail="영상 길이는 0 이상의 유한한 숫자여야 합니다.",
        )
    if Path(file.filename).suffix.lower() not in ALLOWED_VIDEO_SUFFIXES:
        raise HTTPException(
            status_code=422,
            detail="MP4 형식의 영상 파일만 업로드할 수 있습니다.",
        )
    max_upload_bytes = _max_video_upload_bytes()
    max_frame_upload_bytes = _max_video_frame_upload_bytes()
    max_duration_seconds = _max_video_duration_seconds()
    frames = frames or []
    if len(frames) > MAX_VIDEO_FRAMES:
        raise HTTPException(
            status_code=422,
            detail=f"대표 프레임은 최대 {MAX_VIDEO_FRAMES}장까지 업로드할 수 있습니다.",
        )
    for frame in frames:
        suffix = Path(frame.filename or "").suffix.lower()
        if suffix not in ALLOWED_FRAME_SUFFIXES:
            raise HTTPException(
                status_code=422,
                detail="대표 프레임은 JPG, PNG, WEBP 형식만 지원합니다.",
            )

    safe_name = Path(file.filename).name
    stored_name = f"{uuid4().hex}_{safe_name}"
    destination = UPLOAD_DIR / stored_name
    saved_frame_paths: list[Path] = []
    try:
        _copy_upload_with_limit(file, destination, max_upload_bytes)
        actual_duration_seconds = _inspect_uploaded_mp4(destination)
        if actual_duration_seconds > max_duration_seconds:
            raise HTTPException(
                status_code=422,
                detail=(
                    "영상의 실제 재생시간이 허용된 최대 길이를 초과했습니다. "
                    f"현재 제한은 {max_duration_seconds:g}초입니다."
                ),
            )
        for index, frame in enumerate(frames, start=1):
            suffix = Path(frame.filename or "").suffix.lower()
            frame_destination = (
                UPLOAD_DIR
                / f"{destination.stem}_frame_{index:02d}{suffix}"
            )
            saved_frame_paths.append(frame_destination)
            _copy_upload_with_limit(
                frame,
                frame_destination,
                max_frame_upload_bytes,
                content_label="대표 프레임",
            )
            _validate_uploaded_frame(frame_destination, suffix)
        video = models.Video(
            campaign_id=campaign_id,
            filename=safe_name,
            file_path=_stored_file_path(destination),
            duration_seconds=actual_duration_seconds,
            caption_text=caption_text,
            transcript_text=transcript_text,
            ocr_text=ocr_text,
            detected_objects_text=detected_objects_text,
        )
        db.add(video)
        db.commit()
        db.refresh(video)
        return video
    except Exception:
        db.rollback()
        destination.unlink(missing_ok=True)
        for frame_path in saved_frame_paths:
            frame_path.unlink(missing_ok=True)
        raise
    finally:
        file.file.close()
        for frame in frames:
            frame.file.close()


@router.get("/campaigns/{campaign_id}/videos", response_model=list[schemas.VideoRead])
def list_videos(campaign_id: int, db: Session = Depends(get_db)):
    if db.get(models.Campaign, campaign_id) is None:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")
    return db.scalars(
        select(models.Video).where(models.Video.campaign_id == campaign_id).order_by(models.Video.created_at.desc())
    ).all()


@router.get(
    "/campaigns/{campaign_id}/video-history",
    response_model=list[schemas.CampaignVideoHistoryRead],
)
def list_video_history(campaign_id: int, db: Session = Depends(get_db)):
    if db.get(models.Campaign, campaign_id) is None:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")
    videos = db.scalars(
        select(models.Video)
        .options(selectinload(models.Video.video_result))
        .where(models.Video.campaign_id == campaign_id)
        .order_by(models.Video.created_at.desc())
    ).all()
    return [
        {
            "id": video.id,
            "campaign_id": video.campaign_id,
            "filename": video.filename,
            "duration_seconds": video.duration_seconds,
            "created_at": video.created_at,
            "analyzed": video.video_result is not None,
            "score": video.video_result.score if video.video_result else None,
            "final_verdict": video.video_result.final_verdict if video.video_result else None,
            "summary_text": video.video_result.summary_text if video.video_result else None,
        }
        for video in videos
    ]


@router.get("/exports/videos.csv")
def export_videos_csv(db: Session = Depends(get_db)):
    videos = db.scalars(
        select(models.Video)
        .options(
            selectinload(models.Video.campaign),
            selectinload(models.Video.video_result),
        )
        .order_by(models.Video.campaign_id, models.Video.id)
    ).all()

    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(
        ["캠페인아이디", "브랜드명", "영상아이디", "영상파일이름", "점수", "통과여부"]
    )
    for video in videos:
        result = video.video_result
        if result is not None:
            score = f"{result.score:g}"
            verdict = VERDICT_LABELS.get(result.final_verdict, result.final_verdict)
        else:
            score = ""
            verdict = "평가 전"
        writer.writerow(
            [
                video.campaign_id,
                video.campaign.brand_name if video.campaign else "",
                video.id,
                video.filename,
                score,
                verdict,
            ]
        )

    return Response(
        content=output.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="videos_export.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/videos/{video_id}", response_model=schemas.VideoRead)
def get_video(video_id: int, db: Session = Depends(get_db)):
    video = db.get(models.Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="영상을 찾을 수 없습니다.")
    return video


@router.delete("/videos/{video_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_video(video_id: int, db: Session = Depends(get_db)):
    video = db.get(models.Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="영상을 찾을 수 없습니다.")

    stored_path = video.file_path
    db.delete(video)
    db.commit()

    _delete_video_files(stored_path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/videos/{video_id}/analyze", response_model=schemas.FullResultRead)
def analyze(
    video_id: int,
    payload: schemas.VideoAnalyzeRequest | None = None,
    db: Session = Depends(get_db),
):
    video = db.scalar(
        select(models.Video)
        .options(selectinload(models.Video.campaign))
        .where(models.Video.id == video_id)
    )
    if video is None:
        raise HTTPException(status_code=404, detail="영상을 찾을 수 없습니다.")

    items = db.scalars(
        select(models.GuidelineItem)
        .where(models.GuidelineItem.campaign_id == video.campaign_id)
        .order_by(models.GuidelineItem.id)
    ).all()
    if not items:
        return _save_failed_evaluation(
            db,
            video_id,
            [],
            "분석할 체크리스트 항목이 없습니다. 먼저 가이드라인을 생성해 주세요.",
        )

    db.execute(delete(models.ItemResult).where(models.ItemResult.video_id == video_id))
    db.execute(delete(models.VideoResult).where(models.VideoResult.video_id == video_id))
    db.flush()

    evidence_path = _frame_evidence_path(video)
    frame_evidence_ready = False
    stale_evidence_cleared = False
    try:
        evidence_path.unlink(missing_ok=True)
        stale_evidence_cleared = True
        enrich_video_evidence(video, list(items))
        frame_evidence_ready = evidence_path.is_file()
        db.flush()
        evaluation_outcomes = analyze_video(
            list(items),
            video,
            video.campaign,
            payload.prompt_text if payload else "",
        )
        return _save_successful_evaluation(
            db,
            video_id,
            list(items),
            evaluation_outcomes,
        )
    except VideoEvaluationError as exc:
        db.rollback()
        return _save_failed_evaluation(
            db,
            video_id,
            list(items),
            exc.detail,
            preserve_frame_analysis=(
                frame_evidence_ready
                or (stale_evidence_cleared and evidence_path.is_file())
            ),
        )
    except Exception as exc:
        db.rollback()
        error_detail = (
            "영상 자동 평가 중 예상하지 못한 오류가 발생했습니다. "
            f"({type(exc).__name__}: {str(exc)[:500]})"
        )
        return _save_failed_evaluation(
            db,
            video_id,
            list(items),
            error_detail,
            preserve_frame_analysis=(
                frame_evidence_ready
                or (stale_evidence_cleared and evidence_path.is_file())
            ),
        )
