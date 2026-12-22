from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Callable

from frameflow.config import AppConfig, SUPPORTED_EXTENSIONS
from frameflow.core.metadata.extractor import MetadataError, extract_metadata
from frameflow.core.models import PhotoRecord, ScanSummary
from frameflow.core.storage.source import SourceReader, SourceFile, fingerprint
from frameflow.db.repository import PhotoRepository, ProjectRepository


LOGGER = logging.getLogger("frameflow.scanner")
ProgressCallback = Callable[[int, int, str], None]
BatchCallback = Callable[[list[PhotoRecord]], None]


class ScanService:
    def __init__(
        self,
        project_repo: ProjectRepository,
        photo_repo: PhotoRepository,
        config: AppConfig,
    ):
        self.project_repo = project_repo
        self.photo_repo = photo_repo
        self.config = config

    def scan(
        self,
        project_id: str,
        source_root: Path,
        recursive: bool,
        cancel_event: threading.Event | None = None,
        on_progress: ProgressCallback | None = None,
        on_batch: BatchCallback | None = None,
    ) -> ScanSummary:
        cancel_event = cancel_event or threading.Event()
        summary = ScanSummary()
        generation = self.project_repo.begin_scan(project_id)
        formats = {SUPPORTED_EXTENSIONS[ext] for ext in self.config.supported_extensions}
        LOGGER.info("scan started project=%s root=%s generation=%s", project_id, source_root, generation)

        try:
            reader = SourceReader(source_root)
            files = list(
                reader.iter_files(
                    extensions=self.config.supported_extensions,
                    recursive=recursive,
                    excluded_dir_names=self.config.excluded_dir_names,
                    cancel_event=cancel_event,
                )
            )
        except Exception as exc:
            LOGGER.exception("source discovery failed: %s", source_root)
            count = self.photo_repo.count(project_id)
            self.project_repo.finish_scan(project_id, "FAILED", count)
            summary.error_message = f"无法读取源目录：{exc}"
            return summary

        summary.discovered = len(files)
        total = len(files)
        if reader.incomplete or cancel_event.is_set():
            summary.cancelled = cancel_event.is_set()
            summary.error_message = "已取消扫描" if summary.cancelled else "目录读取不完整，已保留原索引"
            self.project_repo.finish_scan(project_id, "CANCELLED" if summary.cancelled else "FAILED",
                                          self.photo_repo.count(project_id))
            return summary
        if total == 0:
            self.photo_repo.delete_stale(project_id, generation, formats)
            self.project_repo.finish_scan(project_id, "DONE", 0)
            if on_progress:
                on_progress(0, 0, "")
            LOGGER.info("scan finished project=%s discovered=0 indexed=0 errors=0", project_id)
            return summary

        batch: list[PhotoRecord] = []
        processed = 0
        for source_file in files:
            if cancel_event.is_set():
                summary.cancelled = True
                break
            processed += 1
            record = self._read_one(project_id, source_file)
            if record.scan_status == "ERROR":
                summary.errors += 1
            batch.append(record)
            if len(batch) >= 50:
                saved = self.photo_repo.upsert_many(project_id, batch, generation)
                if on_batch:
                    on_batch(saved)
                summary.indexed += len(saved)
                batch.clear()
            if on_progress:
                on_progress(processed, total, source_file.relative_path)

        if batch and not cancel_event.is_set():
            saved = self.photo_repo.upsert_many(project_id, batch, generation)
            if on_batch:
                on_batch(saved)
            summary.indexed += len(saved)
            batch.clear()

        if summary.cancelled or cancel_event.is_set():
            summary.cancelled = True
            count = self.photo_repo.count(project_id)
            self.project_repo.finish_scan(project_id, "CANCELLED", count)
            summary.error_message = "扫描已取消"
            return summary

        try:
            self.photo_repo.delete_stale(project_id, generation, formats)
        except Exception:
            LOGGER.exception("failed to remove stale photo rows")

        count = self.photo_repo.count(project_id)
        self.project_repo.finish_scan(project_id, "DONE", count)
        summary.indexed = count
        if on_progress:
            on_progress(total, total, "")
        LOGGER.info(
            "scan finished project=%s discovered=%s indexed=%s errors=%s",
            project_id,
            summary.discovered,
            summary.indexed,
            summary.errors,
        )
        return summary

    def _read_one(self, project_id: str, source_file: SourceFile) -> PhotoRecord:
        suffix = Path(source_file.relative_path).suffix.casefold()
        file_format = SUPPORTED_EXTENSIONS.get(suffix, suffix.lstrip(".").upper())
        record = PhotoRecord(
            id=0,
            project_id=project_id,
            file_path=str(source_file.path),
            relative_path=source_file.relative_path,
            file_name=Path(source_file.relative_path).name,
            file_size=source_file.size,
            file_format=file_format,
            file_mtime_ns=source_file.mtime_ns,
            thumbnail_status="PENDING",
            pair_key=Path(source_file.relative_path).stem.casefold(),
        )
        try:
            record.file_hash = fingerprint(source_file.path)
            metadata = extract_metadata(source_file.path, file_format)
            record.width = metadata.width
            record.height = metadata.height
            record.capture_time = metadata.capture_time
            record.camera_model = metadata.camera_model
            record.lens_model = metadata.lens_model
            record.focal_length = metadata.focal_length
            record.aperture = metadata.aperture
            record.shutter_speed = metadata.shutter_speed
            record.iso = metadata.iso
            record.exposure_compensation = metadata.exposure_compensation
            record.orientation = metadata.orientation
            record.gps_lat = metadata.gps_lat
            record.gps_lon = metadata.gps_lon
            record.scan_status = "INDEXED"
        except MetadataError as exc:
            record.scan_status = "ERROR"
            record.error_message = str(exc)
        except Exception as exc:
            LOGGER.warning("metadata read failed for %s: %s", source_file.path, exc)
            record.scan_status = "ERROR"
            record.error_message = f"{type(exc).__name__}: {exc}"
        return record
