import csv
import io
import json
import shutil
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


router = APIRouter(tags=["videos"])
BACKEND_DIR = Path(__file__).resolve().parents[1]
UPLOAD_DIR = Path(__file__).resolve().parents[1] / "uploads" / "videos"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_VIDEO_FRAMES = 5
ALLOWED_FRAME_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
VERDICT_LABELS = {
    "pass": "통과",
    "revision_request": "수정 요청",
    "fail": "반려",
    "human_review": "사람 검수 필요",
}


def _stored_file_path(destination: Path) -> str:
    try:
        display_path = destination.relative_to(BACKEND_DIR)
    except ValueError:
        display_path = destination
    return str(display_path).replace("\\", "/")


def _delete_video_files(stored_path: str) -> None:
    path = Path(stored_path)
    candidate = path.resolve() if path.is_absolute() else (BACKEND_DIR / path).resolve()
    for frame_path in candidate.parent.glob(f"{candidate.stem}_frame_*"):
        frame_path.unlink(missing_ok=True)
    candidate.unlink(missing_ok=True)


def _save_failed_evaluation(
    db: Session,
    video_id: int,
    items: list[models.GuidelineItem],
    error_detail: str,
) -> dict:
    db.execute(delete(models.ItemResult).where(models.ItemResult.video_id == video_id))
    db.execute(delete(models.VideoResult).where(models.VideoResult.video_id == video_id))
    db.flush()

    for item in items:
        db.add(
            models.ItemResult(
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
        )

    required_max = sum(
        float(item.score_weight)
        for item in items
        if item.guideline_type in {"do", "dont"}
    )
    db.add(
        models.VideoResult(
            video_id=video_id,
            required_max=required_max,
            required_completion_rate=0.0,
            score=0.0,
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
    if duration_seconds is not None and duration_seconds < 0:
        raise HTTPException(status_code=422, detail="영상 길이는 0 이상이어야 합니다.")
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
        with destination.open("wb") as output:
            shutil.copyfileobj(file.file, output)
        for index, frame in enumerate(frames, start=1):
            suffix = Path(frame.filename or "").suffix.lower()
            frame_destination = (
                UPLOAD_DIR
                / f"{destination.stem}_frame_{index:02d}{suffix}"
            )
            with frame_destination.open("wb") as output:
                shutil.copyfileobj(frame.file, output)
            saved_frame_paths.append(frame_destination)
        video = models.Video(
            campaign_id=campaign_id,
            filename=safe_name,
            file_path=_stored_file_path(destination),
            duration_seconds=duration_seconds,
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
        raise HTTPException(status_code=409, detail="분석 전에 체크리스트를 생성해 주세요.")

    db.execute(delete(models.ItemResult).where(models.ItemResult.video_id == video_id))
    db.execute(delete(models.VideoResult).where(models.VideoResult.video_id == video_id))
    db.flush()

    try:
        enrich_video_evidence(video, list(items))
        db.flush()
        evaluation_outcomes = analyze_video(
            list(items),
            video,
            video.campaign,
            payload.prompt_text if payload else "",
        )
    except VideoEvaluationError as exc:
        db.rollback()
        return _save_failed_evaluation(
            db,
            video_id,
            list(items),
            exc.detail,
        )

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

    score = calculate_score(list(items), item_results)
    result = models.VideoResult(
        video_id=video_id,
        required_max=score.required_max,
        required_completion_rate=score.required_completion_rate,
        score=score.score,
        final_verdict=score.final_verdict,
        main_rejection_reason_codes=__import__("json").dumps(score.main_rejection_reason_codes, ensure_ascii=False),
        summary_text=score.summary_text,
        evaluation_status="success",
        evaluation_error="",
    )
    db.add(result)
    db.commit()

    from routers.results import build_result_response

    return build_result_response(video_id, db)
