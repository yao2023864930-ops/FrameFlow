from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_path: Mapped[str] = mapped_column(Text, nullable=False)
    source_volume_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_relative_root: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(32), default=utc_now, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(32), default=utc_now, onupdate=utc_now, nullable=False)
    last_opened_at: Mapped[str] = mapped_column(String(32), default=utc_now, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", nullable=False)
    scan_status: Mapped[str] = mapped_column(String(16), default="IDLE", nullable=False)
    ai_status: Mapped[str] = mapped_column(String(16), default="OFF", nullable=False)
    photo_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    selected_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    scan_generation: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    photos: Mapped[list["Photo"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )


class Photo(Base):
    __tablename__ = "photos"
    __table_args__ = (
        UniqueConstraint("project_id", "relative_path", name="uq_photo_project_path"),
        Index("ix_photos_project_capture", "project_id", "capture_time"),
        Index("ix_photos_project_name", "project_id", "file_name"),
        Index("ix_photos_project_status", "project_id", "scan_status"),
        Index("ix_photos_project_pair", "project_id", "pair_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    relative_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_name: Mapped[str] = mapped_column(String(1024), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    file_mtime_ns: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    file_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    file_format: Mapped[str] = mapped_column(String(8), nullable=False)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    capture_time: Mapped[str | None] = mapped_column(String(19), nullable=True)
    camera_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    lens_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    focal_length: Mapped[float | None] = mapped_column(Float, nullable=True)
    aperture: Mapped[float | None] = mapped_column(Float, nullable=True)
    shutter_speed: Mapped[str | None] = mapped_column(String(32), nullable=True)
    iso: Mapped[int | None] = mapped_column(Integer, nullable=True)
    exposure_compensation: Mapped[float | None] = mapped_column(Float, nullable=True)
    orientation: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gps_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    gps_lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    thumbnail_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    thumbnail_status: Mapped[str] = mapped_column(String(16), default="PENDING", nullable=False)
    scan_status: Mapped[str] = mapped_column(String(16), default="INDEXED", nullable=False)
    scan_generation: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    pair_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    created_at: Mapped[str] = mapped_column(String(32), default=utc_now, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(32), default=utc_now, onupdate=utc_now, nullable=False)

    project: Mapped[Project] = relationship(back_populates="photos")
    selection: Mapped["Selection | None"] = relationship(
        back_populates="photo", cascade="all, delete-orphan", uselist=False, passive_deletes=True
    )
    metric: Mapped["PhotoMetric | None"] = relationship(
        back_populates="photo", cascade="all, delete-orphan", uselist=False, passive_deletes=True
    )


class Selection(Base):
    __tablename__ = "selections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    photo_id: Mapped[int] = mapped_column(
        ForeignKey("photos.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    status: Mapped[str] = mapped_column(String(16), default="UNDECIDED", nullable=False)
    rating: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    color_label: Mapped[str | None] = mapped_column(String(16), nullable=True)
    is_favorite: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(32), default=utc_now, onupdate=utc_now, nullable=False)

    photo: Mapped[Photo] = relationship(back_populates="selection")


class SelectionHistory(Base):
    __tablename__ = "selection_history"
    __table_args__ = (
        Index("ix_selection_history_batch", "batch_id", "undone"),
        Index("ix_selection_history_photo", "photo_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(36), nullable=False)
    photo_id: Mapped[int] = mapped_column(
        ForeignKey("photos.id", ondelete="CASCADE"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    old_status: Mapped[str] = mapped_column(String(16), nullable=False)
    new_status: Mapped[str] = mapped_column(String(16), nullable=False)
    old_rating: Mapped[int] = mapped_column(Integer, nullable=False)
    new_rating: Mapped[int] = mapped_column(Integer, nullable=False)
    old_color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    new_color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    old_favorite: Mapped[int] = mapped_column(Integer, nullable=False)
    new_favorite: Mapped[int] = mapped_column(Integer, nullable=False)
    was_created: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    undone: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[str] = mapped_column(String(32), default=utc_now, nullable=False)


class RatingOrigin(Base):
    """Absent on pre-0.5 history. Never infer authorship for such rows."""
    __tablename__ = "rating_origins"

    history_id: Mapped[int] = mapped_column(
        ForeignKey("selection_history.id", ondelete="CASCADE"), primary_key=True
    )
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    eligible: Mapped[int] = mapped_column(Integer, nullable=False)
    signature: Mapped[str] = mapped_column(String(64), nullable=False)


class PhotoMetric(Base):
    __tablename__ = "photo_metrics"

    photo_id: Mapped[int] = mapped_column(
        ForeignKey("photos.id", ondelete="CASCADE"), primary_key=True
    )
    phash: Mapped[str | None] = mapped_column(String(32), nullable=True)
    dhash: Mapped[str | None] = mapped_column(String(32), nullable=True)
    sharpness: Mapped[float | None] = mapped_column(Float, nullable=True)
    algorithm_version: Mapped[str] = mapped_column(String(16), default="local-v1", nullable=False)
    computed_at: Mapped[str] = mapped_column(String(32), default=utc_now, nullable=False)

    photo: Mapped[Photo] = relationship(back_populates="metric")


class PhotoGroup(Base):
    __tablename__ = "photo_groups"
    __table_args__ = (Index("ix_photo_groups_project_type", "project_id", "group_type"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    group_type: Mapped[str] = mapped_column(String(16), nullable=False)
    group_name: Mapped[str] = mapped_column(String(255), nullable=False)
    similarity_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    algorithm_version: Mapped[str] = mapped_column(String(16), default="local-v1", nullable=False)
    user_modified: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[str] = mapped_column(String(32), default=utc_now, nullable=False)

    members: Mapped[list["PhotoGroupMember"]] = relationship(
        back_populates="group", cascade="all, delete-orphan", passive_deletes=True
    )


class PhotoGroupMember(Base):
    __tablename__ = "photo_group_members"
    __table_args__ = (
        UniqueConstraint("group_id", "photo_id", name="uq_group_photo"),
        Index("ix_group_member_photo", "photo_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_id: Mapped[int] = mapped_column(
        ForeignKey("photo_groups.id", ondelete="CASCADE"), nullable=False
    )
    photo_id: Mapped[int] = mapped_column(
        ForeignKey("photos.id", ondelete="CASCADE"), nullable=False
    )
    similarity_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    is_ai_recommended: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    user_removed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    group: Mapped[PhotoGroup] = relationship(back_populates="members")
    photo: Mapped[Photo] = relationship()


class AIAnalysis(Base):
    __tablename__ = "ai_analyses"
    __table_args__ = (
        UniqueConstraint("cache_key", name="uq_ai_cache_key"),
        Index("ix_ai_photo_task", "photo_id", "task_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    photo_id: Mapped[int] = mapped_column(
        ForeignKey("photos.id", ondelete="CASCADE"), nullable=False
    )
    task_type: Mapped[str] = mapped_column(String(24), default="RISK_SCENE", nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(24), nullable=False)
    rules_version: Mapped[str] = mapped_column(String(24), nullable=False)
    preview_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    cache_key: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="ANALYZING", nullable=False)
    ai_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    risk_types: Mapped[str | None] = mapped_column(Text, nullable=True)
    scene: Mapped[str | None] = mapped_column(String(32), nullable=True)
    recommendation: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    analyzed_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(32), default=utc_now, nullable=False)


class AIRecommendation(Base):
    __tablename__ = "ai_recommendations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analysis_id: Mapped[int] = mapped_column(
        ForeignKey("ai_analyses.id", ondelete="CASCADE"), nullable=False
    )
    photo_id: Mapped[int] = mapped_column(
        ForeignKey("photos.id", ondelete="CASCADE"), nullable=False
    )
    recommendation: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    applied_by_human: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    applied_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[str] = mapped_column(String(32), default=utc_now, nullable=False)


class AIUsage(Base):
    __tablename__ = "ai_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    request_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    estimated_cost: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[str] = mapped_column(String(32), default=utc_now, nullable=False)
