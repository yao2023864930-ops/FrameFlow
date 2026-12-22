from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, Qt, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView

from frameflow.config import RAW_EXTENSIONS
from frameflow.core.image.thumbnails import ThumbnailGenerator


class _Bus(QObject):
    wanted = frozenset()
    ready = Signal(object, QImage, str)


class _ReadImage(QRunnable):
    def __init__(self, bus, key, generator):
        super().__init__()
        self.bus, self.key, self.generator = bus, key, generator

    def run(self):
        _, filename, mtime, full = self.key
        if self.key not in self.bus.wanted:
            self.bus.ready.emit(self.key, QImage(), "cancelled")
            return
        path = Path(filename)
        try:
            if path.stat().st_mtime_ns != mtime:
                raise ValueError("文件已更换，请重新扫描")
            if path.suffix.lower() in RAW_EXTENSIONS and full:
                import rawpy
                with rawpy.imread(filename) as raw:
                    pixels = raw.postprocess(use_camera_wb=True, output_bps=8)
                    h, w, _ = pixels.shape
                    image = QImage(pixels.data, w, h, pixels.strides[0],
                                   QImage.Format.Format_RGB888).copy()
            else:
                loader = (self.generator._raw_image if path.suffix.lower() in RAW_EXTENSIONS
                          else self.generator._regular_image)
                with loader(path) as preview:
                    preview.thumbnail((2400, 2400))
                    rgb = preview.convert("RGB")
                    image = QImage(rgb.tobytes(), rgb.width, rgb.height, rgb.width * 3,
                                   QImage.Format.Format_RGB888).copy()
            self.bus.ready.emit(self.key, image, "")
        except Exception as exc:
            self.bus.ready.emit(self.key, QImage(), str(exc))


class Viewer(QGraphicsView):
    info = Signal(str)
    navigate = Signal(int)

    def __init__(self, generator):
        super().__init__()
        self.generator = ThumbnailGenerator(generator.paths, size=2400)
        self.setScene(QGraphicsScene(self))
        self.item = self.scene().addPixmap(QPixmap())
        self.item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("border: none; background: #101113")
        self.bus = _Bus(self)
        self.bus.ready.connect(self._loaded)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.cache = OrderedDict()
        self.current = None
        self.zoom = 0.
        self.full = False
        self.neighbors = []
        self.anchor = QPointF(.5, .5)
        self.pending = set()

    @staticmethod
    def key(photo, full=False):
        return photo.id, photo.file_path, photo.file_mtime_ns, full

    def load(self, photo, thumb, neighbors):
        if self.current and self.full and self.zoom and not self.item.pixmap().isNull():
            self.anchor = self._relative(self.viewport().rect().center())
        self.current = self.key(photo)
        self.neighbors = [self.key(p) for p in neighbors if p]
        self.bus.wanted = frozenset([self.current, self.current[:-1] + (True,), *self.neighbors])
        self.full = False
        self.item.setPixmap(thumb or QPixmap())
        self._fit()
        self.info.emit("加载预览…")
        self._request(self.current, 10)
        if self.zoom:
            self._request(self.current[:-1] + (True,), 11)

    def reset(self):
        self.current = None
        self.zoom = 0.
        self.anchor = QPointF(.5, .5)
        self.item.setPixmap(QPixmap())
        self.cache.clear()
        self.bus.wanted = frozenset()
        self.pool.clear()
        self.pending.clear()

    def _request(self, key, priority):
        if key in self.cache:
            self.cache.move_to_end(key)
            self._display(key, self.cache[key])
        elif key not in self.pending:
            self.pending.add(key)
            self.pool.start(_ReadImage(self.bus, key, self.generator), priority)

    def _loaded(self, key, image, error):
        self.pending.discard(key)
        if not self.current:
            return
        if error == "cancelled":
            if key in self.bus.wanted and (not key[-1] or self.zoom):
                self._request(key, 10)
            return
        if image.isNull():
            if key[:-1] == self.current[:-1]:
                if key[-1]:
                    self.zoom = 0.
                    self._fit()
                self.info.emit("解码失败 · " + error[:36])
            return
        if key not in self.bus.wanted:
            return
        if not key[-1]:
            self.cache[key] = image
            while len(self.cache) > 5:
                self.cache.popitem(last=False)
        self._display(key, image)

    def _display(self, key, image):
        if key[:-1] != self.current[:-1] or (self.full and not key[-1]):
            return
        self.full = key[-1]
        self.item.setPixmap(QPixmap.fromImage(image))
        self._fit()
        if self.zoom:
            self._scale()
        if not key[-1]:
            for neighbor in self.neighbors:
                self._request(neighbor, 0)

    def _fit(self):
        rect = self.item.boundingRect()
        self.setSceneRect(rect)
        if not rect.isEmpty():
            self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        self.info.emit("原图" if self.full else "预览")

    def _relative(self, position):
        rect = self.item.boundingRect()
        point = self.mapToScene(position)
        return QPointF(max(0., min(1., point.x()/max(1., rect.width()))),
                       max(0., min(1., point.y()/max(1., rect.height()))))

    def _scale(self):
        if not self.full:
            self.info.emit("解码原图…")
            self._request(self.current[:-1] + (True,), 11)
            return
        self.resetTransform()
        factor = self.zoom / self.devicePixelRatioF()
        self.scale(factor, factor)
        rect = self.item.boundingRect()
        self.centerOn(self.anchor.x()*rect.width(), self.anchor.y()*rect.height())
        self.info.emit(f"原图  {self.zoom:.0%}")

    def set_zoom(self, zoom):
        if not self.current:
            return
        self.zoom = zoom
        if not zoom:
            self.anchor = QPointF(.5, .5)
            self._fit()
        else:
            self._scale()

    def wheelEvent(self, event):
        if not self.current or self.item.pixmap().isNull():
            return
        pos = event.position().toPoint()
        self.anchor = self._relative(pos)
        current = self.zoom or self.transform().m11() * self.devicePixelRatioF()
        zoom = max(.08, min(6., current * (1.22 if event.angleDelta().y() > 0 else 1/1.22)))
        rect = self.item.boundingRect()
        if self.full:
            offset = pos - self.viewport().rect().center()
            self.anchor -= QPointF(offset.x()/rect.width(), offset.y()/rect.height()) * (self.devicePixelRatioF()/zoom)
        self.set_zoom(zoom)

    def mouseDoubleClickEvent(self, event):
        self.anchor = self._relative(event.position().toPoint())
        self.set_zoom(0. if self.zoom else 1.)
        event.accept()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "zoom") and not self.zoom:
            self._fit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.navigate.emit(-1 if event.key() == Qt.Key.Key_Left else 1)
        else:
            super().keyPressEvent(event)
