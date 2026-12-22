from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QGraphicsBlurEffect, QGraphicsPixmapItem, QGraphicsScene, QWidget

from frameflow.ui.theme.tokens import ThemeTokens


def blur_strip(source: QPixmap, side: str, width: int, radius: int, tint: QColor) -> QPixmap:
    if source.isNull() or source.width() <= 0 or source.height() <= 0:
        return QPixmap()
    strip_width = min(max(40, width + 12), source.width())
    if side == "left":
        strip = source.copy(0, 0, strip_width, source.height())
    else:
        strip = source.copy(source.width() - strip_width, 0, strip_width, source.height())

    scene = QGraphicsScene()
    scene.setSceneRect(0, 0, strip.width(), strip.height())
    item = QGraphicsPixmapItem(strip)
    effect = QGraphicsBlurEffect()
    effect.setBlurRadius(radius)
    effect.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
    item.setGraphicsEffect(effect)
    scene.addItem(item)

    image = QImage(strip.size(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    scene.render(painter, QRectF(image.rect()), QRectF(0, 0, strip.width(), strip.height()))
    painter.end()

    mask = QImage(strip.size(), QImage.Format.Format_ARGB32_Premultiplied)
    mask.fill(Qt.GlobalColor.transparent)
    gradient = QLinearGradient(0, 0, strip.width(), 0)
    if side == "left":
        gradient.setColorAt(0.0, QColor(tint.red(), tint.green(), tint.blue(), 205))
        gradient.setColorAt(0.45, QColor(tint.red(), tint.green(), tint.blue(), 120))
        gradient.setColorAt(1.0, QColor(tint.red(), tint.green(), tint.blue(), 0))
    else:
        gradient.setColorAt(0.0, QColor(tint.red(), tint.green(), tint.blue(), 0))
        gradient.setColorAt(0.55, QColor(tint.red(), tint.green(), tint.blue(), 120))
        gradient.setColorAt(1.0, QColor(tint.red(), tint.green(), tint.blue(), 205))
    mask_painter = QPainter(mask)
    mask_painter.fillRect(mask.rect(), gradient)
    mask_painter.end()

    painter = QPainter(image)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    painter.drawImage(0, 0, mask)
    painter.end()

    # Crop the blurred strip to the requested display width.
    if side == "left":
        cropped = image.copy(0, 0, min(width, image.width()), image.height())
    else:
        cropped = image.copy(max(0, image.width() - width), 0, min(width, image.width()), image.height())
    return QPixmap.fromImage(cropped)


class EdgeBlur(QWidget):
    def __init__(self, side: str, tokens: ThemeTokens, parent=None, width: int = 30, radius: int = 10):
        super().__init__(parent)
        self.side = side
        self.tokens = tokens
        self.blur_radius = radius
        self._pixmap = QPixmap()
        self._enabled = True
        self._reduced = False
        self.setFixedWidth(width)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.setVisible(enabled and (not self._pixmap.isNull() or self._reduced))

    def set_reduced(self, reduced: bool) -> None:
        self._reduced = reduced
        if reduced:
            self._pixmap = QPixmap()
            self.setVisible(self._enabled)

    def show_gradient(self) -> None:
        self._pixmap = QPixmap()
        self.setVisible(self._enabled)
        self.update()

    def set_source(self, source: QPixmap) -> None:
        if self._reduced:
            self.show_gradient()
            return
        self._pixmap = blur_strip(
            source,
            self.side,
            self.width(),
            self.blur_radius,
            QColor(self.tokens.surface),
        )
        self.setVisible(self._enabled and not self._pixmap.isNull())
        self.update()

    def clear(self) -> None:
        self._pixmap = QPixmap()
        self.setVisible(False)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        if not self._pixmap.isNull():
            painter.drawPixmap(0, 0, self._pixmap)
        else:
            gradient = QLinearGradient(0, 0, self.width() if self.side == "left" else 0, 0)
            color = QColor(self.tokens.surface)
            color.setAlpha(150)
            transparent = QColor(self.tokens.surface)
            transparent.setAlpha(0)
            gradient.setColorAt(0.0, color if self.side == "left" else transparent)
            gradient.setColorAt(1.0, transparent if self.side == "left" else color)
            painter.fillRect(self.rect(), gradient)
