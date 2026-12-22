from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, QRunnable, Signal

from frameflow.core.export.service import ExportPlan, ExportService


LOGGER = logging.getLogger("frameflow.export.task")


class ExportSignals(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)


class ExportTask(QRunnable):
    def __init__(self, service: ExportService, plan: ExportPlan):
        super().__init__()
        self.service = service
        self.plan = plan
        self.signals = ExportSignals()
        self.cancel_event = threading.Event()
        self.setAutoDelete(True)

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            summary = self.service.execute(
                self.plan,
                cancel_event=self.cancel_event,
                on_progress=self.signals.progress.emit,
            )
            self.signals.finished.emit(summary)
        except Exception as exc:
            LOGGER.exception("export task failed")
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")


class ExportRetryTask(QRunnable):
    def __init__(self, service: ExportService, items, strategy: str):
        super().__init__()
        self.service = service
        self.items = items
        self.strategy = strategy
        self.signals = ExportSignals()
        self.cancel_event = threading.Event()
        self.setAutoDelete(True)

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            summary = self.service.retry_failed(
                self.items,
                self.strategy,
                cancel_event=self.cancel_event,
                on_progress=self.signals.progress.emit,
            )
            self.signals.finished.emit(summary)
        except Exception as exc:
            LOGGER.exception("export retry failed")
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")
