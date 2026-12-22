from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json


def photo_signature(photo) -> str:
    """Shared with the original pick cache. A filename alone cannot identify a capture."""
    parts = [photo.id, photo.file_hash, photo.file_size, photo.file_mtime_ns]
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


@dataclass(slots=True)
class ProjectRecord:
    id: str
    name: str
    source_path: str
    source_volume_id: str | None
    source_relative_root: str | None
    photo_count: int = 0
    selected_count: int = 0
    scan_status: str = "IDLE"
    ai_status: str = "OFF"
    created_at: str = ""
    updated_at: str = ""
    last_opened_at: str = ""
    scan_generation: int = 0


@dataclass(slots=True)
class PhotoRecord:
    id: int
    project_id: str
    file_path: str
    relative_path: str
    file_name: str
    file_size: int
    file_format: str
    file_mtime_ns: int = 0
    file_hash: str | None = None
    width: int | None = None
    height: int | None = None
    capture_time: str | None = None
    camera_model: str | None = None
    lens_model: str | None = None
    focal_length: float | None = None
    aperture: float | None = None
    shutter_speed: str | None = None
    iso: int | None = None
    exposure_compensation: float | None = None
    orientation: int | None = None
    gps_lat: float | None = None
    gps_lon: float | None = None
    thumbnail_path: str | None = None
    thumbnail_status: str = "PENDING"
    scan_status: str = "INDEXED"
    error_message: str | None = None
    pair_key: str | None = None
    selection_status: str = "UNDECIDED"
    rating: int = 0
    color_label: str | None = None
    is_favorite: bool = False
    sharpness: float | None = None
    phash: str | None = None
    group_id: int | None = None
    group_type: str | None = None
    group_size: int = 0
    ai_status: str = "NOT_ANALYZED"
    ai_risk_level: str | None = None
    ai_risk_types: list[str] | None = None
    ai_scene: str | None = None
    ai_recommendation: str | None = None
    ai_confidence: float | None = None
    ai_reasoning: str | None = None
    pick: dict | None = None

    @property
    def dimensions(self) -> str:
        if self.width and self.height:
            return f"{self.width} × {self.height}"
        return "—"


@dataclass(slots=True)
class GroupMemberRecord:
    photo_id: int
    file_name: str
    relative_path: str
    thumbnail_path: str | None = None
    similarity_score: float = 0.0
    is_ai_recommended: bool = False


@dataclass(slots=True)
class GroupRecord:
    id: int
    project_id: str
    group_type: str
    group_name: str
    similarity_score: float
    user_modified: bool
    members: list[GroupMemberRecord]


@dataclass(slots=True)
class AnalysisSummary:
    analyzed: int = 0
    errors: int = 0
    groups: int = 0
    cancelled: bool = False
    error_message: str | None = None


@dataclass(slots=True)
class AIAnalysisRecord:
    photo_id: int
    status: str = "NOT_ANALYZED"
    risk_level: str | None = None
    risk_types: list[str] | None = None
    scene: str | None = None
    recommendation: str | None = None
    confidence: float | None = None
    reasoning: str | None = None
    analyzed_at: str | None = None
    error_message: str | None = None


@dataclass(slots=True)
class AISummary:
    analyzed: int = 0
    cached: int = 0
    errors: int = 0
    cancelled: bool = False
    request_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    error_message: str | None = None


@dataclass(slots=True)
class SelectionRecord:
    photo_id: int
    status: str = "UNDECIDED"
    rating: int = 0
    color_label: str | None = None
    is_favorite: bool = False
    updated_at: str = ""


@dataclass(slots=True)
class SelectionCounts:
    total: int = 0
    undecided: int = 0
    selected: int = 0
    rejected: int = 0
    favorites: int = 0



@dataclass(slots=True)
class ScanSummary:
    discovered: int = 0
    indexed: int = 0
    errors: int = 0
    cancelled: bool = False
    error_message: str | None = None
