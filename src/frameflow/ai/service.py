from __future__ import annotations

import hashlib
import json
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

import keyring
from sqlalchemy import select

from frameflow.ai.provider import (
    PROMPT_VERSION,
    RULES_VERSION,
    AIProviderError,
    DeepSeekProvider,
    VisionProvider,
)
from frameflow.core.image.thumbnails import ThumbnailGenerator
from frameflow.core.models import AIAnalysisRecord, AISummary
from frameflow.db.models import AIAnalysis, AIRecommendation, AIUsage, Photo, PhotoGroup, PhotoGroupMember
from frameflow.db.repository import PhotoRepository
from frameflow.db.session import Database


LOGGER = logging.getLogger("frameflow.ai")
ProgressCallback = Callable[[int, int, str], None]
KEYRING_SERVICE = "FrameFlow"
KEYRING_USERNAME = "deepseek_api_key"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class AISettings:
    provider: str = "deepseek"
    base_url: str = "https://api.deepseek.com"
    model: str = "deepseek-flash"


def load_api_key() -> str | None:
    try:
        return keyring.get_password(KEYRING_SERVICE, KEYRING_USERNAME)
    except Exception as exc:
        LOGGER.warning("keyring read failed: %s", exc)
        return None


def build_provider(settings: AISettings) -> VisionProvider:
    key = load_api_key()
    if not key:
        raise AIProviderError("API Key 未配置")
    if settings.provider != "deepseek":
        raise AIProviderError(f"unsupported provider: {settings.provider}")
    return DeepSeekProvider(api_key=key, base_url=settings.base_url, model=settings.model)


class AIService:
    def __init__(self, database: Database, photos: PhotoRepository, thumbnails: ThumbnailGenerator):
        self.db = database
        self.photos = photos
        self.thumbnails = thumbnails

    def analyze_photos(
        self,
        project_id: str,
        photo_ids: list[int],
        provider: VisionProvider,
        force: bool = False,
        cancel_event: threading.Event | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> AISummary:
        cancel_event = cancel_event or threading.Event()
        summary = AISummary()
        unique_ids = sorted({int(value) for value in photo_ids})
        total = len(unique_ids)
        usage = AIUsage(
            project_id=project_id,
            provider=provider.name,
            model_name=provider.model,
            request_count=0,
            input_tokens=0,
            output_tokens=0,
            estimated_cost=0.0,
            created_at=_now(),
        )
        for index, photo_id in enumerate(unique_ids, start=1):
            if cancel_event.is_set():
                summary.cancelled = True
                break
            photo = self.photos.get(photo_id)
            if photo is None:
                summary.errors += 1
                continue
            preview_hash = ""
            try:
                relative = self.thumbnails.ensure(project_id, photo)
                preview_bytes = (self.thumbnails.paths.cache_dir / relative).read_bytes()
                preview_hash = hashlib.sha256(preview_bytes).hexdigest()
                cache_key = hashlib.sha256(
                    f"{preview_hash}|{provider.name}|{provider.model}|"
                    f"{PROMPT_VERSION}|{RULES_VERSION}|RISK_SCENE".encode("utf-8")
                ).hexdigest()
                if not force and self._has_cached(cache_key):
                    summary.cached += 1
                    if on_progress:
                        on_progress(index, total, photo.file_name)
                    continue
                result = provider.analyze_photo(
                    preview_bytes, f"photo:{photo.id}", cancel_event
                )
                self._save_result(
                    project_id,
                    photo,
                    cache_key,
                    preview_hash,
                    provider,
                    result,
                )
                summary.analyzed += 1
                summary.request_count += 1
                summary.input_tokens += result.input_tokens
                summary.output_tokens += result.output_tokens
                usage.request_count += 1
                usage.input_tokens += result.input_tokens
                usage.output_tokens += result.output_tokens
            except AIProviderError as exc:
                summary.errors += 1
                self._save_failure(project_id, photo, provider, str(exc), preview_hash)
            except Exception as exc:
                summary.errors += 1
                LOGGER.warning("AI analysis failed for photo %s: %s", photo_id, exc)
                self._save_failure(project_id, photo, provider, f"{type(exc).__name__}: {exc}", preview_hash)
            if on_progress:
                on_progress(index, total, photo.file_name)
        if usage.request_count:
            with self.db.write_session() as session:
                session.add(usage)
        if on_progress:
            on_progress(total, total, "")
        return summary

    def _has_cached(self, cache_key: str) -> bool:
        with self.db.session() as session:
            row = session.scalar(
                select(AIAnalysis).where(
                    AIAnalysis.cache_key == cache_key,
                    AIAnalysis.status == "ANALYZED",
                )
            )
            return row is not None

    def _save_result(self, project_id, photo, cache_key, preview_hash, provider, result) -> None:
        with self.db.write_session() as session:
            analysis = session.scalar(
                select(AIAnalysis).where(AIAnalysis.cache_key == cache_key)
            )
            if analysis is None:
                analysis = AIAnalysis(
                    photo_id=photo.id,
                    cache_key=cache_key,
                    preview_hash=preview_hash,
                    task_type="RISK_SCENE",
                    provider=provider.name,
                    model_name=provider.model,
                    prompt_version=PROMPT_VERSION,
                    rules_version=RULES_VERSION,
                    created_at=_now(),
                )
                session.add(analysis)
            analysis.status = "ANALYZED"
            analysis.ai_score = result.result.technical_score
            analysis.risk_level = result.result.risk_level
            analysis.risk_types = json.dumps(result.result.risk_types, ensure_ascii=False)
            analysis.scene = result.result.scene
            analysis.recommendation = result.result.recommendation
            analysis.reasoning = result.result.reasoning
            analysis.confidence = result.result.confidence
            analysis.result_json = json.dumps(result.result.model_dump(), ensure_ascii=False)
            analysis.analyzed_at = _now()
            analysis.error_message = None
            session.flush()
            recommendation = session.scalar(
                select(AIRecommendation).where(AIRecommendation.analysis_id == analysis.id)
            )
            if recommendation is None:
                recommendation = AIRecommendation(
                    analysis_id=analysis.id,
                    photo_id=photo.id,
                    recommendation=result.result.recommendation,
                    reason=result.result.reasoning,
                    confidence=result.result.confidence,
                    created_at=_now(),
                )
                session.add(recommendation)
            else:
                recommendation.recommendation = result.result.recommendation
                recommendation.reason = result.result.reasoning
                recommendation.confidence = result.result.confidence

    def _save_failure(self, project_id, photo, provider, message, preview_hash) -> None:
        if not preview_hash:
            return
        cache_key = hashlib.sha256(
            f"{preview_hash}|{provider.name}|{provider.model}|"
            f"{PROMPT_VERSION}|{RULES_VERSION}|RISK_SCENE".encode("utf-8")
        ).hexdigest()
        with self.db.write_session() as session:
            analysis = session.scalar(
                select(AIAnalysis).where(AIAnalysis.cache_key == cache_key)
            )
            if analysis is None:
                analysis = AIAnalysis(
                    photo_id=photo.id,
                    cache_key=cache_key,
                    preview_hash=preview_hash,
                    task_type="RISK_SCENE",
                    provider=provider.name,
                    model_name=provider.model,
                    prompt_version=PROMPT_VERSION,
                    rules_version=RULES_VERSION,
                    created_at=_now(),
                )
                session.add(analysis)
            analysis.status = "FAILED"
            analysis.error_message = message[:1000]

    def results_for_project(self, project_id: str) -> dict[int, AIAnalysisRecord]:
        with self.db.session() as session:
            rows = session.scalars(
                select(AIAnalysis)
                .join(Photo, Photo.id == AIAnalysis.photo_id)
                .where(Photo.project_id == project_id, AIAnalysis.task_type == "RISK_SCENE")
                .order_by(AIAnalysis.id.desc())
            ).all()
            latest: dict[int, AIAnalysisRecord] = {}
            for row in rows:
                if row.photo_id in latest:
                    continue
                try:
                    risk_types = json.loads(row.risk_types) if row.risk_types else []
                except json.JSONDecodeError:
                    risk_types = []
                latest[row.photo_id] = AIAnalysisRecord(
                    photo_id=row.photo_id,
                    status=row.status,
                    risk_level=row.risk_level,
                    risk_types=risk_types,
                    scene=row.scene,
                    recommendation=row.recommendation,
                    confidence=row.confidence,
                    reasoning=row.reasoning,
                    analyzed_at=row.analyzed_at,
                    error_message=row.error_message,
                )
            return latest

    def usage_for_project(self, project_id: str) -> tuple[int, int, int]:
        with self.db.session() as session:
            rows = session.scalars(
                select(AIUsage).where(AIUsage.project_id == project_id)
            ).all()
            return (
                sum(row.request_count for row in rows),
                sum(row.input_tokens for row in rows),
                sum(row.output_tokens for row in rows),
            )

    def apply_group_preferences(self, project_id: str) -> int:
        """Rank group members using existing per-photo AI suggestions.

        This is a transparent local ranking of AI outputs, not a separate
        multimodal group-comparison call. It only updates group member advice
        flags; it never writes human selections.
        """
        recommendation_weight = {"KEEP": 3, "REVIEW": 2, "REJECT": 1}
        updated = 0
        with self.db.write_session() as session:
            groups = session.scalars(
                select(PhotoGroup).where(PhotoGroup.project_id == project_id)
            ).all()
            for group in groups:
                member_ids = [member.photo_id for member in group.members]
                if not member_ids:
                    continue
                analyses = session.scalars(
                    select(AIAnalysis)
                    .where(
                        AIAnalysis.photo_id.in_(member_ids),
                        AIAnalysis.status == "ANALYZED",
                        AIAnalysis.task_type == "RISK_SCENE",
                    )
                    .order_by(AIAnalysis.id.desc())
                ).all()
                latest: dict[int, AIAnalysis] = {}
                for analysis in analyses:
                    latest.setdefault(analysis.photo_id, analysis)
                if not latest:
                    continue

                def score(photo_id: int) -> tuple[float, float, float]:
                    analysis = latest.get(photo_id)
                    if analysis is None:
                        return (0.0, 0.0, 0.0)
                    return (
                        float(recommendation_weight.get(analysis.recommendation or "REVIEW", 2)),
                        float(analysis.ai_score or 0.0),
                        float(analysis.confidence or 0.0),
                    )

                ranked = sorted(member_ids, key=score, reverse=True)
                keep = min(3, max(1, len(ranked) // 2))
                recommended = set(ranked[:keep])
                for member in group.members:
                    member.is_ai_recommended = 1 if member.photo_id in recommended else 0
                updated += len(recommended)
            return updated
