from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QPixmap, QPixmapCache

from frameflow.core.models import PhotoRecord
from frameflow.core.tasks.runner import ThumbnailService
from frameflow.paths import AppPaths


LOGGER = logging.getLogger("frameflow.model")

PhotoIdRole = int(Qt.ItemDataRole.UserRole) + 1
ThumbnailRole = int(Qt.ItemDataRole.UserRole) + 2
ScanStatusRole = int(Qt.ItemDataRole.UserRole) + 3
PhotoRole = int(Qt.ItemDataRole.UserRole) + 4


class PhotoListModel(QAbstractListModel):
    def __init__(
        self,
        paths: AppPaths,
        thumbnail_service: ThumbnailService,
        parent=None,
    ):
        super().__init__(parent)
        self.paths = paths
        self.thumbnail_service = thumbnail_service
        self._rows: list[PhotoRecord] = []
        self._by_id: dict[int, int] = {}
        self._requested: set[int] = set()
        self.thumbnail_service.signals.ready.connect(self._on_thumbnail_ready)
        self.thumbnail_service.signals.failed.connect(self._on_thumbnail_failed)

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        photo = self._rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return photo.file_name
        if role == Qt.ItemDataRole.ToolTipRole:
            if photo.error_message:
                return f"{photo.relative_path}\n{photo.error_message}"
            if photo.pick:
                p = photo.pick
                return f"{photo.relative_path}\n{p['model']} · {p['grade']} · {p['reason']}"
            return photo.relative_path
        if role == PhotoIdRole:
            return photo.id
        if role == ScanStatusRole:
            return photo.scan_status
        if role == PhotoRole:
            return photo
        if role == ThumbnailRole:
            return self._thumbnail_for(photo)
        return None

    def set_photos(self, photos: list[PhotoRecord]) -> None:
        self.beginResetModel()
        self._rows = list(photos)
        self._by_id = {photo.id: index for index, photo in enumerate(self._rows)}
        self._requested.clear()
        self.endResetModel()

    def append_photos(self, photos: list[PhotoRecord]) -> None:
        new_rows = [photo for photo in photos if photo.id not in self._by_id]
        if not new_rows:
            return
        start = len(self._rows)
        self.beginInsertRows(QModelIndex(), start, start + len(new_rows) - 1)
        for offset, photo in enumerate(new_rows):
            self._rows.append(photo)
            self._by_id[photo.id] = start + offset
        self.endInsertRows()

    def clear(self) -> None:
        self.set_photos([])

    def photo_at(self, row: int) -> PhotoRecord | None:
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def photo_by_id(self, photo_id: int) -> PhotoRecord | None:
        row = self._by_id.get(photo_id)
        return self._rows[row] if row is not None else None

    def row_for_id(self, photo_id: int) -> int:
        return self._by_id.get(photo_id, -1)

    def thumbnail_for(self, photo_id: int) -> QPixmap | None:
        photo = self.photo_by_id(photo_id)
        return self._thumbnail_for(photo) if photo else None

    def _thumbnail_for(self, photo: PhotoRecord) -> QPixmap | None:
        if not photo.thumbnail_path:
            if photo.id not in self._requested and photo.thumbnail_status != "ERROR":
                self._requested.add(photo.id)
                self.thumbnail_service.request(photo.project_id, photo)
            return None
        absolute = self.paths.cache_dir / photo.thumbnail_path
        if not absolute.exists():
            if photo.id not in self._requested and photo.thumbnail_status != "ERROR":
                self._requested.add(photo.id)
                self.thumbnail_service.request(photo.project_id, photo)
            return None
        key = f"frameflow-thumb-{photo.thumbnail_path}-{absolute.stat().st_mtime_ns}"
        pixmap = QPixmapCache.find(key)
        if pixmap is not None and not pixmap.isNull():
            return pixmap
        loaded = QPixmap(str(absolute))
        if loaded.isNull():
            return None
        QPixmapCache.insert(key, loaded)
        return loaded

    def _on_thumbnail_ready(self, photo_id: int, relative_path: str) -> None:
        row = self._by_id.get(photo_id)
        self.thumbnail_service.mark_done(photo_id)
        self._requested.discard(photo_id)
        if row is None:
            return
        photo = self._rows[row]
        photo.thumbnail_path = relative_path
        photo.thumbnail_status = "READY"
        index = self.index(row, 0)
        self.dataChanged.emit(index, index, [ThumbnailRole])

    def _on_thumbnail_failed(self, photo_id: int, error: str) -> None:
        row = self._by_id.get(photo_id)
        self.thumbnail_service.mark_done(photo_id)
        self._requested.discard(photo_id)
        if row is None:
            return
        photo = self._rows[row]
        photo.thumbnail_status = "ERROR"
        photo.error_message = photo.error_message or error
        index = self.index(row, 0)
        self.dataChanged.emit(index, index, [ThumbnailRole])
