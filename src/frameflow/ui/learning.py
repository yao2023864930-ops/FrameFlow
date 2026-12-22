"""Compute feedback away from the grid's keyboard and thumbnail event loop."""
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from frameflow.ai.learning import Profile, load_profile


class _Signals(QObject):
    finished = Signal(int, object)


class _Load(QRunnable):
    def __init__(self, db, generation):
        super().__init__()
        self.db = db
        self.generation = generation
        self.signals = _Signals()

    def run(self):
        try:
            profile = load_profile(self.db)
        except Exception:
            # Fail back to the original comparison without blocking manual selection.
            profile = None
        self.signals.finished.emit(self.generation, profile)


class ProfileLoader(QObject):
    changed = Signal()

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.profile = Profile()
        self.generation = 0
        self.dirty = True
        self.failed = False
        self.task = None
        self._requested = False

    def invalidate(self):
        # Do not reshuffle a comparison under the cursor after each keystroke.
        self.generation += 1
        self.dirty = True
        self.failed = False
        self._requested = False

    def reset(self):
        self.invalidate()
        self.profile = Profile()
        self.dirty = False
        self.changed.emit()

    def request(self):
        if not self.dirty:
            return
        if self.task:
            self._requested = True
            return
        self._requested = False
        self.task = _Load(self.db, self.generation)
        self.task.signals.finished.connect(self._complete)
        QThreadPool.globalInstance().start(self.task)

    def _complete(self, generation, profile):
        self.task = None
        if generation != self.generation:
            if self._requested:
                self.request()
            return
        self.profile = profile or Profile()
        self.failed = self.dirty = profile is None
        self.changed.emit()
