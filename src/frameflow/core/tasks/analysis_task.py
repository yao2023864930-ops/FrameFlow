from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, QRunnable, Signal


LOGGER = logging.getLogger("frameflow.analysis.task")


class AnalysisSignals(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)


class AnalysisTask(QRunnable):
    def __init__(self, service, project_id: str, force: bool = False):
        super().__init__()
        self.service = service
        self.project_id = project_id
        self.force = force
        self.signals = AnalysisSignals()
        self.cancel_event = threading.Event()
        self.setAutoDelete(True)

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            summary = self.service.analyze_project(
                self.project_id,
                force=self.force,
                cancel_event=self.cancel_event,
                on_progress=self.signals.progress.emit,
            )
            self.signals.finished.emit(summary)
        except Exception as exc:
            LOGGER.exception("analysis task failed")
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")
