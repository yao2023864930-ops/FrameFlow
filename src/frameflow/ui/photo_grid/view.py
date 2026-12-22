from __future__ import annotations

from PySide6.QtCore import QItemSelectionModel, QModelIndex, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QListView

from frameflow.ui.photo_grid.delegate import PhotoCardDelegate
from frameflow.ui.photo_grid.model import PhotoIdRole, PhotoListModel
from frameflow.ui.theme.tokens import ThemeTokens


class PhotoGridView(QListView):
    current_photo_changed = Signal(int)
    scroll_stopped = Signal()
    rating_requested = Signal(int)
    zoom_requested = Signal(int)
    toggle_requested = Signal()
    undo_requested = Signal()

    def __init__(self, model: PhotoListModel, tokens: ThemeTokens, parent=None):
        super().__init__(parent)
        self.tokens = tokens
        self.setModel(model)
        self.setItemDelegate(PhotoCardDelegate(tokens, self))
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QListView.SelectionMode.ExtendedSelection)
        self.setSelectionBehavior(QListView.SelectionBehavior.SelectItems)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setLayoutMode(QListView.LayoutMode.Batched)
        self.setBatchSize(64)
        self.setSpacing(0)
        self._desired_size = 210
        self._reflow = QTimer(self)
        self._reflow.setSingleShot(True)
        self._reflow.timeout.connect(self._resize_cells)
        self._resize_cells()
        self.setMouseTracking(True)
        self.setStyleSheet("QListView { background: transparent; }")
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.setInterval(180)
        self._scroll_timer.timeout.connect(self.scroll_stopped)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.selectionModel().currentChanged.connect(self._on_current_changed)

    def _on_scroll(self, _value: int) -> None:
        self._scroll_timer.start()

    def _on_current_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if current.isValid():
            photo_id = current.data(PhotoIdRole)
            if photo_id is not None:
                self.current_photo_changed.emit(int(photo_id))

    def set_thumbnail_size(self, size: int) -> None:
        self._desired_size = max(116, min(560, int(size)))
        self._resize_cells()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_reflow"):
            self._reflow.start(40)

    def _resize_cells(self):
        width = max(116, self.width() - self.verticalScrollBar().sizeHint().width() - 2)
        cols = max(1, round(width / self._desired_size))
        size = min(width // cols, 620)
        self.setGridSize(QSize(size, int(min(size, self._desired_size * 1.15) * 0.84) + 36))
        self.doItemsLayout()
        if self.currentIndex().isValid():
            self.scrollTo(self.currentIndex())
        self.viewport().update()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom_requested.emit(24 if event.angleDelta().y() > 0 else -24)
            event.accept()
            return
        super().wheelEvent(event)

    def selected_photo_ids(self) -> list[int]:
        ids: list[int] = []
        for index in self.selectionModel().selectedIndexes():
            photo_id = index.data(PhotoIdRole)
            if photo_id is not None:
                ids.append(int(photo_id))
        return ids

    def select_first(self) -> None:
        model = self.model()
        if model is not None and model.rowCount() > 0:
            self.setCurrentIndex(model.index(0, 0))

    def select_all_photos(self) -> None:
        self.selectAll()

    def invert_selection(self) -> None:
        model = self.model()
        if model is None:
            return
        selected_rows = {index.row() for index in self.selectionModel().selectedIndexes()}
        self.selectionModel().clearSelection()
        for row in range(model.rowCount()):
            if row not in selected_rows:
                self.selectionModel().select(
                    model.index(row, 0),
                    QItemSelectionModel.SelectionFlag.Select
                    | QItemSelectionModel.SelectionFlag.Rows,
                )

    def clear_photo_selection(self) -> None:
        self.selectionModel().clearSelection()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        modifiers = event.modifiers()
        control = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        if control and key == Qt.Key.Key_Z:
            self.undo_requested.emit()
            event.accept()
            return
        if control and key == Qt.Key.Key_A:
            self.select_all_photos()
            event.accept()
            return
        if control and key == Qt.Key.Key_I:
            self.invert_selection()
            event.accept()
            return
        if key == Qt.Key.Key_Escape:
            self.clear_photo_selection()
            event.ignore()
            return
        if not control and Qt.Key.Key_0 <= key <= Qt.Key.Key_5:
            self.rating_requested.emit(key - Qt.Key.Key_0)
            return
        if key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.toggle_requested.emit()
            return
        super().keyPressEvent(event)
