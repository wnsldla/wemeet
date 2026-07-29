from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


GuidelineType = Literal["do", "dont", "extra"]
ItemStatus = Literal["PASS", "FAIL", "HUMAN_REVIEW"]


# The guideline normalizer only assigns product1..product3 aliases.
MAX_CAMPAIGN_PRODUCTS = 3


class CampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    brand_name: str = Field(min_length=1, max_length=200)
    product_names: list[str] = Field(min_length=1, max_length=MAX_CAMPAIGN_PRODUCTS)

    @field_validator("product_names")
    @classmethod
    def _clean_product_names(cls, value: list[str]) -> list[str]:
        names = [name.strip() for name in value if name and name.strip()]
        if not names:
            raise ValueError("평가 제품을 하나 이상 입력해 주세요.")
        if any(len(name) > 200 for name in names):
            raise ValueError("제품명은 200자 이하여야 합니다.")
        if len(names) > MAX_CAMPAIGN_PRODUCTS:
            raise ValueError(
                f"평가 제품은 최대 {MAX_CAMPAIGN_PRODUCTS}개까지 등록할 수 있습니다."
            )
        return names


class CampaignRead(CampaignCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime


class GuidelineNormalizeRequest(BaseModel):
    raw_guideline_text: str = Field(min_length=1)


class CampaignGuidelineUpdate(BaseModel):
    raw_guideline_text: str


class CampaignGuidelineRead(CampaignGuidelineUpdate):
    model_config = ConfigDict(from_attributes=True)

    campaign_id: int
    updated_at: datetime | None


class DocumentNormalizationRead(BaseModel):
    filename: str
    document_type: Literal["pdf", "docx"]
    item_count: int
    warning: str | None = None
    items: list["GuidelineItemRead"]


class GuidelineItemUpdate(BaseModel):
    source_page: str = Field(default="", max_length=80)
    guideline_type: GuidelineType
    original_clause: str = Field(min_length=1)
    applicable_product: str = Field(
        default="UNSPECIFIED",
        min_length=1,
        max_length=100,
        pattern=r"^(?:product[1-3](?:\|product[1-3]){0,2}|ALL|UNSPECIFIED)$",
    )
    requirement_text: str = Field(min_length=1)
    group: str = Field(min_length=1, max_length=80)
    pass_condition: str = Field(min_length=1)
    fail_condition: str = Field(min_length=1)
    critical_flag: bool = False
    score_weight: float = Field(gt=0, le=100)


class GuidelineItemRead(GuidelineItemUpdate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    campaign_id: int
    item_id: str


class VideoRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    campaign_id: int
    filename: str
    file_path: str
    duration_seconds: float | None
    caption_text: str
    transcript_text: str
    ocr_text: str
    detected_objects_text: str
    created_at: datetime


class CampaignVideoHistoryRead(BaseModel):
    id: int
    campaign_id: int
    filename: str
    duration_seconds: float | None
    created_at: datetime
    analyzed: bool
    score: float | None
    final_verdict: str | None
    summary_text: str | None


class VideoAnalyzeRequest(BaseModel):
    prompt_text: str = Field(default="", max_length=50_000)


class ItemResultOverride(BaseModel):
    status: ItemStatus
    evidence_text: str | None = None


class ItemResultRead(BaseModel):
    id: int
    item_id: str
    requirement_text: str
    guideline_type: str
    group: str
    status: str
    is_approved: bool
    score_awarded: float
    evidence_text: str
    rejection_reason_code: str | None
    needs_human_review: bool
    confidence: float


class VideoResultRead(BaseModel):
    video_id: int
    score: float
    required_max: float
    required_completion_rate: float
    final_verdict: str
    main_rejection_reason_codes: list[str]
    summary_text: str
    evaluation_status: Literal["success", "failed"]
    evaluation_error: str | None = None


class FullResultRead(BaseModel):
    video_result: VideoResultRead
    item_results: list[ItemResultRead]
