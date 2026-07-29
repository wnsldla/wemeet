from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    brand_name: Mapped[str] = mapped_column(String(200))
    product_name: Mapped[str] = mapped_column(String(200))
    creator_native_language: Mapped[str] = mapped_column(String(100), default="")
    official_event_name: Mapped[str] = mapped_column(String(250), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    guideline_items: Mapped[list["GuidelineItem"]] = relationship(
        back_populates="campaign", cascade="all, delete-orphan", order_by="GuidelineItem.id"
    )
    guideline_source: Mapped["CampaignGuideline | None"] = relationship(
        back_populates="campaign", cascade="all, delete-orphan", uselist=False
    )
    videos: Mapped[list["Video"]] = relationship(
        back_populates="campaign", cascade="all, delete-orphan", order_by="Video.id"
    )


class CampaignGuideline(Base):
    __tablename__ = "campaign_guidelines"

    campaign_id: Mapped[int] = mapped_column(
        ForeignKey("campaigns.id", ondelete="CASCADE"), primary_key=True
    )
    raw_guideline_text: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )

    campaign: Mapped[Campaign] = relationship(back_populates="guideline_source")


class GuidelineItem(Base):
    __tablename__ = "guideline_items"
    __table_args__ = (UniqueConstraint("campaign_id", "item_id", name="uq_campaign_item_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[str] = mapped_column(String(30))
    alternative_group_id: Mapped[str] = mapped_column(String(30), default="")
    source_page: Mapped[str] = mapped_column(String(80), default="")
    guideline_type: Mapped[str] = mapped_column(String(20))
    group: Mapped[str] = mapped_column(String(80))
    original_clause: Mapped[str] = mapped_column(Text, default="")
    applicable_product: Mapped[str] = mapped_column(String(100), default="UNSPECIFIED")
    requirement_text: Mapped[str] = mapped_column(Text)
    detection_method: Mapped[str] = mapped_column(String(40))
    critical_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    score_weight: Mapped[float] = mapped_column(Float, default=1.0)
    need_human_check: Mapped[bool] = mapped_column(Boolean, default=False)
    pass_condition: Mapped[str] = mapped_column(Text, default="")
    fail_condition: Mapped[str] = mapped_column(Text, default="")

    campaign: Mapped[Campaign] = relationship(back_populates="guideline_items")
    item_results: Mapped[list["ItemResult"]] = relationship(
        back_populates="guideline_item", cascade="all, delete-orphan"
    )


class Video(Base):
    __tablename__ = "videos"

    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    file_path: Mapped[str] = mapped_column(String(500))
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    caption_text: Mapped[str] = mapped_column(Text, default="")
    transcript_text: Mapped[str] = mapped_column(Text, default="")
    ocr_text: Mapped[str] = mapped_column(Text, default="")
    detected_objects_text: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    campaign: Mapped[Campaign] = relationship(back_populates="videos")
    item_results: Mapped[list["ItemResult"]] = relationship(
        back_populates="video", cascade="all, delete-orphan", order_by="ItemResult.id"
    )
    video_result: Mapped["VideoResult | None"] = relationship(
        back_populates="video", cascade="all, delete-orphan", uselist=False
    )


class ItemResult(Base):
    __tablename__ = "item_results"
    __table_args__ = (UniqueConstraint("video_id", "guideline_item_id", name="uq_video_guideline_result"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    guideline_item_id: Mapped[int] = mapped_column(
        ForeignKey("guideline_items.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(30))
    is_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    score_awarded: Mapped[float] = mapped_column(Float, default=0.0)
    evidence_text: Mapped[str] = mapped_column(Text)
    rejection_reason_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    needs_human_review: Mapped[bool] = mapped_column(Boolean, default=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)

    video: Mapped[Video] = relationship(back_populates="item_results")
    guideline_item: Mapped[GuidelineItem] = relationship(back_populates="item_results")


class VideoResult(Base):
    __tablename__ = "video_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(
        ForeignKey("videos.id", ondelete="CASCADE"), unique=True, index=True
    )
    required_max: Mapped[float] = mapped_column(Float, default=0.0)
    required_completion_rate: Mapped[float] = mapped_column(Float, default=0.0)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    final_verdict: Mapped[str] = mapped_column(String(30))
    main_rejection_reason_codes: Mapped[str] = mapped_column(Text, default="[]")
    summary_text: Mapped[str] = mapped_column(Text)
    evaluation_status: Mapped[str] = mapped_column(String(20), default="success")
    evaluation_error: Mapped[str] = mapped_column(Text, default="")

    video: Mapped[Video] = relationship(back_populates="video_result")
