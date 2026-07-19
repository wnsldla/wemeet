from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

import models
import schemas
from database import get_db
from services.clova_guideline_normalizer import (
    ClovaNormalizationError,
    RAW_CLOVA_RESPONSE_PATH,
    REPAIRED_CLOVA_RESPONSE_PATH,
    normalize_with_clova,
)
from services.document_text_extractor import DocumentExtractionError, extract_document_text


router = APIRouter(tags=["guidelines"])
MAX_DOCUMENT_SIZE = 20 * 1024 * 1024


def _download_clova_response(path, filename: str):
    if not path.exists():
        raise HTTPException(status_code=404, detail="아직 다운로드할 CLOVA CSV 응답이 없습니다.")
    return FileResponse(
        path=path,
        filename=filename,
        media_type="text/csv; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/guidelines/latest-clova-response")
def download_latest_clova_response():
    return _download_clova_response(RAW_CLOVA_RESPONSE_PATH, "latest_clova_response.csv")


@router.get("/guidelines/latest-clova-repair-response")
def download_latest_clova_repair_response():
    return _download_clova_response(REPAIRED_CLOVA_RESPONSE_PATH, "latest_clova_repair_response.csv")


def _save_guideline_source(
    campaign: models.Campaign,
    raw_guideline_text: str,
    db: Session,
) -> models.CampaignGuideline:
    source = db.get(models.CampaignGuideline, campaign.id)
    if source is None:
        source = models.CampaignGuideline(
            campaign_id=campaign.id,
            raw_guideline_text=raw_guideline_text,
        )
        db.add(source)
    else:
        source.raw_guideline_text = raw_guideline_text
    return source


@router.get(
    "/campaigns/{campaign_id}/guideline-source",
    response_model=schemas.CampaignGuidelineRead,
)
def get_campaign_guideline_source(campaign_id: int, db: Session = Depends(get_db)):
    campaign = db.get(models.Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")
    source = db.get(models.CampaignGuideline, campaign_id)
    if source is None:
        return {
            "campaign_id": campaign_id,
            "raw_guideline_text": "",
            "updated_at": None,
        }
    return source


@router.put(
    "/campaigns/{campaign_id}/guideline-source",
    response_model=schemas.CampaignGuidelineRead,
)
def update_campaign_guideline_source(
    campaign_id: int,
    payload: schemas.CampaignGuidelineUpdate,
    db: Session = Depends(get_db),
):
    campaign = db.get(models.Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")
    source = _save_guideline_source(campaign, payload.raw_guideline_text, db)
    db.commit()
    db.refresh(source)
    return source


def _replace_campaign_guidelines(
    campaign_id: int,
    normalized: list[dict],
    db: Session,
) -> list[models.GuidelineItem]:
    video_ids = db.scalars(select(models.Video.id).where(models.Video.campaign_id == campaign_id)).all()
    if video_ids:
        db.execute(delete(models.ItemResult).where(models.ItemResult.video_id.in_(video_ids)))
        db.execute(delete(models.VideoResult).where(models.VideoResult.video_id.in_(video_ids)))
    db.execute(delete(models.GuidelineItem).where(models.GuidelineItem.campaign_id == campaign_id))
    db.flush()

    items = [models.GuidelineItem(campaign_id=campaign_id, **item) for item in normalized]
    db.add_all(items)
    db.commit()
    for item in items:
        db.refresh(item)
    return items


@router.post(
    "/campaigns/{campaign_id}/guidelines/normalize-document",
    response_model=schemas.DocumentNormalizationRead,
    status_code=status.HTTP_201_CREATED,
)
async def normalize_campaign_guideline_document(
    campaign_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    campaign = db.get(models.Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")
    filename = file.filename or "guideline"
    if not filename.lower().endswith((".pdf", ".docx")):
        raise HTTPException(status_code=422, detail="PDF 또는 DOCX 파일만 업로드할 수 있습니다.")

    try:
        file_bytes = await file.read(MAX_DOCUMENT_SIZE + 1)
    finally:
        await file.close()
    if len(file_bytes) > MAX_DOCUMENT_SIZE:
        raise HTTPException(status_code=413, detail="가이드 문서는 20MB 이하만 업로드할 수 있습니다.")

    try:
        document = extract_document_text(filename, file_bytes)
        normalized = normalize_with_clova(document.text, filename)
    except (DocumentExtractionError, ClovaNormalizationError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    _save_guideline_source(campaign, document.text, db)
    items = _replace_campaign_guidelines(campaign_id, normalized, db)
    return {
        "filename": filename,
        "document_type": document.document_type,
        "item_count": len(items),
        "warning": document.warning,
        "items": items,
    }


@router.post(
    "/campaigns/{campaign_id}/guidelines/normalize",
    response_model=list[schemas.GuidelineItemRead],
    status_code=status.HTTP_201_CREATED,
)
def normalize_campaign_guidelines(
    campaign_id: int,
    payload: schemas.GuidelineNormalizeRequest,
    db: Session = Depends(get_db),
):
    campaign = db.get(models.Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")

    try:
        normalized = normalize_with_clova(payload.raw_guideline_text)
    except ClovaNormalizationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    _save_guideline_source(campaign, payload.raw_guideline_text, db)
    return _replace_campaign_guidelines(campaign_id, normalized, db)


@router.get("/campaigns/{campaign_id}/guidelines", response_model=list[schemas.GuidelineItemRead])
def list_guidelines(campaign_id: int, db: Session = Depends(get_db)):
    if db.get(models.Campaign, campaign_id) is None:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")
    return db.scalars(
        select(models.GuidelineItem)
        .where(models.GuidelineItem.campaign_id == campaign_id)
        .order_by(models.GuidelineItem.id)
    ).all()


@router.put("/guideline-items/{guideline_item_id}", response_model=schemas.GuidelineItemRead)
def update_guideline_item(
    guideline_item_id: int,
    payload: schemas.GuidelineItemUpdate,
    db: Session = Depends(get_db),
):
    item = db.get(models.GuidelineItem, guideline_item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="가이드 항목을 찾을 수 없습니다.")
    requirement_changed = False
    for key, value in payload.model_dump().items():
        setattr(item, key, value)
    if requirement_changed:
        item.pass_condition = f"요구사항 충족: {item.requirement_text}"
        item.fail_condition = f"요구사항 미충족: {item.requirement_text}"
    db.commit()
    db.refresh(item)
    return item
