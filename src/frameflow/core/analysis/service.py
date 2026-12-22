from __future__ import annotations

import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable

from frameflow.core.analysis.grouping import GroupService
from frameflow.core.analysis.hashing import (
    ANALYSIS_VERSION,
    dhash,
    load_gray,
    phash,
    sharpness,
)
from frameflow.core.image.thumbnails import ThumbnailGenerator
from frameflow.core.models import AnalysisSummary
from frameflow.db.models import PhotoMetric
from frameflow.db.repository import PhotoRepository
from frameflow.db.session import Database


LOGGER = logging.getLogger("frameflow.analysis")
ProgressCallback = Callable[[int, int, str], None]


class AnalysisService:
    def __init__(
        self,
        database: Database,
        photos: PhotoRepository,
        groups: GroupService,
        thumbnails: ThumbnailGenerator,
    ):
        self.db = database
        self.photos = photos
        self.groups = groups
        self.thumbnails = thumbnails

    def analyze_project(
        self,
        project_id: str,
        force: bool = False,
        cancel_event: threading.Event | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> AnalysisSummary:
        cancel_event = cancel_event or threading.Event()
        rows = self.photos.list_for_project(project_id)
        summary = AnalysisSummary()
        pending: list[PhotoMetric] = []
        todo = [photo for photo in rows if force or photo.sharpness is None]

        def flush() -> None:
            if not pending:
                return
            with self.db.write_session() as session:
                for metric in pending:
                    session.merge(metric)
            pending.clear()

        def compute(photo):
            relative = self.thumbnails.ensure(project_id, photo)
            gray = load_gray(self.thumbnails.paths.cache_dir / relative)
            return PhotoMetric(
                photo_id=photo.id,
                phash=phash(gray),
                dhash=dhash(gray),
                sharpness=sharpness(gray),
                algorithm_version=ANALYSIS_VERSION,
            )

        if todo:
            workers = max(1, min(4, (os.cpu_count() or 4) - 1))
            with ThreadPoolExecutor(max_workers=workers) as executor:
                futures = {executor.submit(compute, photo): photo for photo in todo}
                for processed, future in enumerate(as_completed(futures), start=1):
                    photo = futures[future]
                    if cancel_event.is_set():
                        summary.cancelled = True
                        break
                    try:
                        pending.append(future.result())
                        summary.analyzed += 1
                        if len(pending) >= 25:
                            flush()
                    except Exception as exc:
                        LOGGER.warning("local analysis failed for %s: %s", photo.file_path, exc)
                        summary.errors += 1
                    if on_progress:
                        on_progress(processed, len(todo), photo.file_name)

        flush()
        if not summary.cancelled:
            summary.groups = self.groups.rebuild(project_id)
        if on_progress:
            on_progress(len(todo), len(todo), "")
        LOGGER.info(
            "analysis finished project=%s analyzed=%s errors=%s groups=%s cancelled=%s",
            project_id,
            summary.analyzed,
            summary.errors,
            summary.groups,
            summary.cancelled,
        )
        return summary
