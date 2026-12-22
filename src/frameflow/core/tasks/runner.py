from __future__ import annotations

import logging
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from frameflow.core.models import ScanSummary
from frameflow.core.scanner.service import ScanService


LOGGER = logging.getLogger("frameflow.tasks")
SCAN_POOL = QThreadPool.globalInstance()


class ScanSignals(QObject):
    progress = Signal(int, int, str)
    batch = Signal(object)
    finished = Signal(object)
    failed = Signal(str)


class ScanTask(QRunnable):
    def __init__(self, service: ScanService, project_id: str, source_root: Path, recursive: bool):
        super().__init__()
        self.service = service
        self.project_id = project_id
        self.source_root = source_root
        self.recursive = recursive
        self.signals = ScanSignals()
        self.cancel_event = threading.Event()
        self.setAutoDelete(True)

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            summary = self.service.scan(
                self.project_id,
                self.source_root,
                recursive=self.recursive,
                cancel_event=self.cancel_event,
                on_progress=self.signals.progress.emit,
                on_batch=self.signals.batch.emit,
            )
            self.signals.finished.emit(summary)
        except Exception as exc:
            LOGGER.exception("scan task failed")
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")


class ThumbnailSignals(QObject):
    ready = Signal(int, str)
    failed = Signal(int, str)


class _ThumbnailTask(QRunnable):
    def __init__(
        self,
        service: "ThumbnailService",
        photo_id: int,
        project_id: str,
        photo,
    ):
        super().__init__()
        self.service = service
        self.photo_id = photo_id
        self.project_id = project_id
        self.photo = photo
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            relative = self.service.generator.ensure(self.project_id, self.photo)
            self.service.photo_repo.set_thumbnail(self.photo_id, relative, "READY")
            self.service.signals.ready.emit(self.photo_id, relative)
        except Exception as exc:
            LOGGER.warning("thumbnail failed for photo %s: %s", self.photo_id, exc)
            try:
                self.service.photo_repo.set_thumbnail(self.photo_id, "", "ERROR")
            except Exception:
                LOGGER.exception("failed to persist thumbnail error")
            self.service.signals.failed.emit(self.photo_id, str(exc))


class ThumbnailService(QObject):
    def __init__(self, generator, photo_repo, max_threads: int = 4):
        super().__init__()
        self.generator = generator
        self.photo_repo = photo_repo
        self.signals = ThumbnailSignals()
        self.signals.ready.connect(self.mark_done)
        self.signals.failed.connect(self.mark_done)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(max_threads)
        self._pending: set[int] = set()

    def request(self, project_id: str, photo) -> None:
        if photo.id in self._pending:
            return
        if photo.thumbnail_path:
            absolute = self.generator.paths.cache_dir / photo.thumbnail_path
            if absolute.exists() and absolute.stat().st_size > 0:
                self.signals.ready.emit(photo.id, photo.thumbnail_path)
                return
        self._pending.add(photo.id)
        task = _ThumbnailTask(self, photo.id, project_id, photo)
        task.signals_owner = self
        self.pool.start(task)

    def mark_done(self, photo_id: int) -> None:
        self._pending.discard(photo_id)
