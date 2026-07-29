import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

import models
import schemas
from database import get_db
from services.scoring import calculate_score
from services.video_evaluation_pipeline import split_visual_timeline


router = APIRouter(tags=["results"])
BACKEND_DIR = Path(__file__).resolve().parents[1]


def _load_frame_analysis(video) -> dict | None:
    video_path = Path(video.file_path)
    resolved = (
        video_path.resolve()
        if video_path.is_absolute()
        else (BACKEND_DIR / video_path).resolve()
    )
    sidecar_path = resolved.parent / f"{resolved.stem}_frame_evidence.json"
    try:
        payload = json.loads(sidecar_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        payload = None
    if isinstance(payload, dict):
        return payload
    _manual_text, timeline = split_visual_timeline(
        video.detected_objects_text
    )
    return timeline


def build_result_response(video_id: int, db: Session) -> dict:
    video_result = db.scalar(select(models.VideoResult).where(models.VideoResult.video_id == video_id))
    if video_result is None:
        raise HTTPException(status_code=404, detail="아직 분석 결과가 없습니다.")
    item_results = db.scalars(
        select(models.ItemResult)
        .options(selectinload(models.ItemResult.guideline_item))
        .where(models.ItemResult.video_id == video_id)
        .order_by(models.ItemResult.id)
    ).all()
    try:
        reason_codes = json.loads(video_result.main_rejection_reason_codes or "[]")
    except json.JSONDecodeError:
        reason_codes = []
    return {
        "video_result": {
            "video_id": video_id,
            "score": video_result.score,
            "required_max": video_result.required_max,
            "required_completion_rate": video_result.required_completion_rate,
            "final_verdict": video_result.final_verdict,
            "main_rejection_reason_codes": reason_codes,
            "summary_text": video_result.summary_text,
            "evaluation_status": video_result.evaluation_status or "success",
            "evaluation_error": video_result.evaluation_error or None,
        },
        "item_results": [
            {
                "id": result.id,
                "item_id": result.guideline_item.item_id,
                "requirement_text": result.guideline_item.requirement_text,
                "guideline_type": result.guideline_item.guideline_type,
                "group": result.guideline_item.group,
                "status": result.status,
                "is_approved": result.is_approved,
                "score_awarded": result.score_awarded,
                "evidence_text": result.evidence_text,
                "rejection_reason_code": result.rejection_reason_code,
                "needs_human_review": result.needs_human_review,
                "confidence": result.confidence,
            }
            for result in item_results
        ],
    }


@router.get("/videos/{video_id}/result", response_model=schemas.FullResultRead)
def get_result(video_id: int, db: Session = Depends(get_db)):
    if db.get(models.Video, video_id) is None:
        raise HTTPException(status_code=404, detail="영상을 찾을 수 없습니다.")
    return build_result_response(video_id, db)


@router.get("/videos/{video_id}/evaluation.json")
def download_evaluation_json(video_id: int, db: Session = Depends(get_db)):
    video = db.get(models.Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="영상을 찾을 수 없습니다.")
    result = build_result_response(video_id, db)
    video_result = result["video_result"]
    payload = {
        "video_id": video_id,
        "campaign_id": video.campaign_id,
        "filename": video.filename,
        "evaluation_status": video_result["evaluation_status"],
        "evaluation_error": video_result["evaluation_error"],
        "video_result": video_result,
        "frame_analysis": _load_frame_analysis(video),
        "items": result["item_results"],
    }
    filename = f"video_{video_id}_evaluation_result.json"
    return Response(
        content=json.dumps(payload, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/item-results/{item_result_id}/override", response_model=schemas.FullResultRead)
def override_item_result(
    item_result_id: int,
    payload: schemas.ItemResultOverride,
    db: Session = Depends(get_db),
):
    item_result = db.scalar(
        select(models.ItemResult)
        .options(selectinload(models.ItemResult.guideline_item))
        .where(models.ItemResult.id == item_result_id)
    )
    if item_result is None:
        raise HTTPException(status_code=404, detail="평가 항목 결과를 찾을 수 없습니다.")

    item_result.status = payload.status
    item_result.is_approved = payload.status == "PASS"
    item_result.score_awarded = item_result.guideline_item.score_weight if payload.status == "PASS" else 0.0
    item_result.needs_human_review = payload.status == "HUMAN_REVIEW"
    item_result.rejection_reason_code = (
        None if payload.status == "PASS" else
        "HUMAN_REVIEW_REQUIRED" if payload.status == "HUMAN_REVIEW" else
        "INSUFFICIENT_EVIDENCE"
    )
    item_result.evidence_text = payload.evidence_text or f"운영자가 결과를 {payload.status}(으)로 변경했습니다."
    item_result.confidence = 1.0
    db.flush()

    all_results = db.scalars(
        select(models.ItemResult).where(models.ItemResult.video_id == item_result.video_id)
    ).all()
    items = db.scalars(
        select(models.GuidelineItem).where(
            models.GuidelineItem.id.in_([result.guideline_item_id for result in all_results])
        )
    ).all()
    score = calculate_score(list(items), list(all_results))
    video_result = db.scalar(
        select(models.VideoResult).where(models.VideoResult.video_id == item_result.video_id)
    )
    if video_result is None:
        video_result = models.VideoResult(video_id=item_result.video_id)
        db.add(video_result)
    video_result.required_max = score.required_max
    video_result.required_completion_rate = score.required_completion_rate
    video_result.score = score.score
    video_result.final_verdict = score.final_verdict
    video_result.main_rejection_reason_codes = json.dumps(score.main_rejection_reason_codes, ensure_ascii=False)
    video_result.summary_text = score.summary_text
    db.commit()
    return build_result_response(item_result.video_id, db)
