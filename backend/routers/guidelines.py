import csv
import io
import json
import re

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

import models
import schemas
from database import get_db
from services.clova_guideline_normalizer import (
    ClovaNormalizationError,
    CSV_HEADERS,
    RAW_CLOVA_RESPONSE_PATH,
    REPAIRED_CLOVA_RESPONSE_PATH,
    normalize_with_clova,
)
from services.document_text_extractor import DocumentExtractionError, extract_document_text
from services.guideline_json import guideline_items_to_json
from services.guideline_normalizer import normalize_guidelines


router = APIRouter(tags=["guidelines"])
MAX_DOCUMENT_SIZE = 20 * 1024 * 1024

# Caption hashtag / account-mention guidelines can't be judged from the video
# itself, so they are force-excluded from the evaluation checklist.
EXCLUDED_ITEM_KEYWORDS = ("해시태그", "계정", "#", "@")
_EXCLUSION_SCAN_FIELDS = (
    "requirement_text",
    "original_clause",
    "pass_condition",
    "fail_condition",
    "group",
)


def _is_excluded_guideline(item: dict) -> bool:
    haystack = " ".join(
        str(item.get(field, "") or "") for field in _EXCLUSION_SCAN_FIELDS
    )
    return any(keyword in haystack for keyword in EXCLUDED_ITEM_KEYWORDS)


def _drop_excluded_guidelines(normalized: list[dict]) -> list[dict]:
    kept = [item for item in normalized if not _is_excluded_guideline(item)]
    for index, item in enumerate(kept, start=1):
        item["item_id"] = f"ITEM_{index:03d}"
    return kept


def _normalize_with_fallback(
    raw_guideline_text: str,
    filename: str = "manual-input.txt",
) -> tuple[list[dict], str | None]:
    try:
        return normalize_with_clova(raw_guideline_text, filename), None
    except ClovaNormalizationError as exc:
        fallback_items = [
            {
                **item,
                "alternative_group_id": "",
                "source_page": "",
                "original_clause": item["requirement_text"],
                "applicable_product": "UNSPECIFIED",
                "need_human_check": True,
            }
            for item in normalize_guidelines(raw_guideline_text)
        ]
        if not fallback_items:
            raise
        warning = (
            f"CLOVA 정규화 중 오류가 발생해 수정 가능한 임시 항목을 만들었습니다: {exc.detail} "
            "각 항목을 확인한 뒤 필요한 내용을 수정해 주세요."
        )
        return fallback_items, warning


def _download_clova_response(path, filename: str):
    if not path.exists():
        raise HTTPException(status_code=404, detail="아직 다운로드할 CLOVA JSON 응답이 없습니다.")
    return FileResponse(
        path=path,
        filename=filename,
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/guidelines/latest-clova-response")
def download_latest_clova_response():
    return _download_clova_response(RAW_CLOVA_RESPONSE_PATH, "latest_clova_response.json")


@router.get("/guidelines/latest-clova-repair-response")
def download_latest_clova_repair_response():
    return _download_clova_response(REPAIRED_CLOVA_RESPONSE_PATH, "latest_clova_repair_response.json")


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

    prepared_items = []
    for item in _drop_excluded_guidelines(normalized):
        prepared = {
            **item,
            "alternative_group_id": item.get("alternative_group_id", ""),
            "applicable_product": item.get("applicable_product", "UNSPECIFIED"),
            "need_human_check": item.get(
                "need_human_check",
                item.get("detection_method") == "human_review",
            ),
        }
        prepared_items.append(prepared)

    items = [
        models.GuidelineItem(campaign_id=campaign_id, **item)
        for item in prepared_items
    ]
    db.add_all(items)
    db.commit()
    for item in items:
        db.refresh(item)
    return items


@router.get("/campaigns/{campaign_id}/guidelines.json")
def download_campaign_guidelines_json(campaign_id: int, db: Session = Depends(get_db)):
    campaign = db.get(models.Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")

    items = db.scalars(
        select(models.GuidelineItem)
        .where(models.GuidelineItem.campaign_id == campaign_id)
        .order_by(models.GuidelineItem.id)
    ).all()
    if not items:
        raise HTTPException(status_code=404, detail="다운로드할 정규화 결과가 없습니다.")

    content = json.dumps(
        guideline_items_to_json(list(items)),
        ensure_ascii=False,
        indent=2,
    )
    return Response(
        content=f"{content}\n",
        media_type="application/json",
        headers={
            "Content-Disposition": (
                f'attachment; filename="campaign_{campaign_id}_normalized_guidelines.json"'
            ),
            "Cache-Control": "no-store",
        },
    )


@router.get("/campaigns/{campaign_id}/guidelines.csv")
def download_campaign_guidelines_csv(campaign_id: int, db: Session = Depends(get_db)):
    campaign = db.get(models.Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")

    items = db.scalars(
        select(models.GuidelineItem)
        .where(models.GuidelineItem.campaign_id == campaign_id)
        .order_by(models.GuidelineItem.id)
    ).all()
    if not items:
        raise HTTPException(status_code=404, detail="다운로드할 정규화 결과가 없습니다.")

    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(CSV_HEADERS)
    for item in items:
        writer.writerow(
            [
                item.item_id,
                item.source_page,
                item.guideline_type,
                item.original_clause,
                item.requirement_text,
                item.detection_method,
                item.group,
                item.pass_condition,
                item.fail_condition,
                str(item.critical_flag).lower(),
                f"{item.score_weight:g}",
            ]
        )

    return Response(
        content=output.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="campaign_{campaign_id}_normalized_guidelines.csv"'
            ),
            "Cache-Control": "no-store",
        },
    )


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
    except DocumentExtractionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    normalized, normalization_warning = _normalize_with_fallback(document.text, filename)

    _save_guideline_source(campaign, document.text, db)
    items = _replace_campaign_guidelines(campaign_id, normalized, db)
    warnings = [warning for warning in (document.warning, normalization_warning) if warning]
    return {
        "filename": filename,
        "document_type": document.document_type,
        "item_count": len(items),
        "warning": " ".join(warnings) or None,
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

    normalized, _ = _normalize_with_fallback(payload.raw_guideline_text)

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


def _next_item_id(campaign_id: int, db: Session) -> str:
    existing_ids = db.scalars(
        select(models.GuidelineItem.item_id).where(
            models.GuidelineItem.campaign_id == campaign_id
        )
    ).all()
    max_index = 0
    for existing in existing_ids:
        match = re.fullmatch(r"ITEM_(\d+)", existing or "")
        if match:
            max_index = max(max_index, int(match.group(1)))
    return f"ITEM_{max_index + 1:03d}"


@router.post(
    "/campaigns/{campaign_id}/guideline-items",
    response_model=schemas.GuidelineItemRead,
    status_code=status.HTTP_201_CREATED,
)
def create_guideline_item(campaign_id: int, db: Session = Depends(get_db)):
    if db.get(models.Campaign, campaign_id) is None:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")

    item = models.GuidelineItem(
        campaign_id=campaign_id,
        item_id=_next_item_id(campaign_id, db),
        alternative_group_id="",
        source_page="",
        guideline_type="do",
        group="기타",
        original_clause="새 평가 항목",
        applicable_product="UNSPECIFIED",
        requirement_text="새 평가 항목",
        detection_method="human_review",
        critical_flag=False,
        score_weight=1.0,
        need_human_check=True,
        pass_condition="통과 조건을 입력하세요.",
        fail_condition="반려 조건을 입력하세요.",
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.put("/guideline-items/{guideline_item_id}", response_model=schemas.GuidelineItemRead)
def update_guideline_item(
    guideline_item_id: int,
    payload: schemas.GuidelineItemUpdate,
    db: Session = Depends(get_db),
):
    item = db.get(models.GuidelineItem, guideline_item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="가이드 항목을 찾을 수 없습니다.")
    for key, value in payload.model_dump().items():
        setattr(item, key, value)
    db.commit()
    db.refresh(item)
    return item


@router.delete(
    "/guideline-items/{guideline_item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_guideline_item(guideline_item_id: int, db: Session = Depends(get_db)):
    item = db.get(models.GuidelineItem, guideline_item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="가이드 항목을 찾을 수 없습니다.")
    db.delete(item)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
