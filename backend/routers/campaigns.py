from pathlib import Path
import shutil

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

import models
import schemas
from database import get_db


router = APIRouter(prefix="/campaigns", tags=["campaigns"])
BACKEND_DIR = Path(__file__).resolve().parents[1]


@router.post("", response_model=schemas.CampaignRead, status_code=status.HTTP_201_CREATED)
def create_campaign(payload: schemas.CampaignCreate, db: Session = Depends(get_db)):
    campaign = models.Campaign(**payload.model_dump())
    db.add(campaign)
    db.commit()
    db.refresh(campaign)
    return campaign


@router.get("", response_model=list[schemas.CampaignRead])
def list_campaigns(db: Session = Depends(get_db)):
    return db.scalars(select(models.Campaign).order_by(models.Campaign.created_at.desc())).all()


@router.get("/{campaign_id}", response_model=schemas.CampaignRead)
def get_campaign(campaign_id: int, db: Session = Depends(get_db)):
    campaign = db.get(models.Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")
    return campaign


@router.put("/{campaign_id}", response_model=schemas.CampaignRead)
def update_campaign(
    campaign_id: int,
    payload: schemas.CampaignCreate,
    db: Session = Depends(get_db),
):
    campaign = db.get(models.Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")
    for key, value in payload.model_dump().items():
        setattr(campaign, key, value)
    db.commit()
    db.refresh(campaign)
    return campaign


@router.delete("/{campaign_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_campaign(campaign_id: int, db: Session = Depends(get_db)):
    campaign = db.scalar(
        select(models.Campaign)
        .options(
            selectinload(models.Campaign.guideline_source),
            selectinload(models.Campaign.guideline_items).selectinload(models.GuidelineItem.item_results),
            selectinload(models.Campaign.videos).selectinload(models.Video.item_results),
            selectinload(models.Campaign.videos).selectinload(models.Video.video_result),
        )
        .where(models.Campaign.id == campaign_id)
    )
    if campaign is None:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")

    stored_paths = [video.file_path for video in campaign.videos]
    db.delete(campaign)
    db.commit()

    for stored_path in stored_paths:
        path = Path(stored_path)
        candidate = path.resolve() if path.is_absolute() else (BACKEND_DIR / path).resolve()
        artifact_paths = list(
            candidate.parent.glob(f"{candidate.stem}_frame_*")
        )
        artifact_paths.append(
            candidate.parent / f"{candidate.stem}_timeline_frames"
        )
        for artifact_path in dict.fromkeys(artifact_paths):
            if artifact_path.is_dir():
                shutil.rmtree(artifact_path, ignore_errors=True)
            else:
                artifact_path.unlink(missing_ok=True)
        candidate.unlink(missing_ok=True)

    return Response(status_code=status.HTTP_204_NO_CONTENT)
