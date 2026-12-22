from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, QRunnable, Signal


LOGGER = logging.getLogger("frameflow.ai.task")


class AISignals(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)


class AITask(QRunnable):
    def __init__(self, service, project_id: str, photo_ids: list[int], provider, force: bool = False):
        super().__init__()
        self.service = service
        self.project_id = project_id
        self.photo_ids = photo_ids
        self.provider = provider
        self.force = force
        self.signals = AISignals()
        self.cancel_event = threading.Event()
        self.setAutoDelete(True)

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            summary = self.service.analyze_photos(
                self.project_id,
                self.photo_ids,
                self.provider,
                force=self.force,
                cancel_event=self.cancel_event,
                on_progress=self.signals.progress.emit,
            )
            self.signals.finished.emit(summary)
        except Exception as exc:
            LOGGER.exception("AI task failed")
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")
