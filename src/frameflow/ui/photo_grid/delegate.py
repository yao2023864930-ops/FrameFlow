from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

from frameflow.ui.photo_grid.model import PhotoRole, ThumbnailRole
from frameflow.ui.theme.appearance import StudioTheme, resolve

NOTES = ["未评分", "略过", "备选", "可用", "优先", "精选"]
GRADE_COLORS = {"好": "#58D99D", "一般": "#FFCF55", "差": "#FF8881"}


def fitted(box: QRectF, width: int, height: int) -> QRectF:
    scale = min(box.width() / width, box.height() / height)
    result = QRectF(0, 0, width * scale, height * scale)
    result.moveCenter(box.center())
    return result


class PhotoCardDelegate(QStyledItemDelegate):
    def __init__(self, tokens, parent):
        super().__init__(parent)
        self.tokens = tokens if isinstance(tokens, StudioTheme) else resolve()
        self.show_names = self.show_badges = True

    def sizeHint(self, option, index) -> QSize:
        return self.parent().gridSize()

    def paint(self, painter, option, index):
        photo = index.data(PhotoRole)
        if not photo:
            return
        painter.save()
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        box = QRectF(option.rect).adjusted(5, 5, -5, -5)
        active = option.state & QStyle.StateFlag.State_Selected
        hover = option.state & QStyle.StateFlag.State_MouseOver
        t = self.tokens
        painter.setBrush(QColor(t.selected if active else t.surface_hover if hover else t.surface_elevated))
        painter.setPen(QPen(QColor(t.emphasis), 2) if active else Qt.PenStyle.NoPen)
        painter.drawRoundedRect(box, 9, 9)
        area = box.adjusted(6, 6, -6, -31)
        pix = index.data(ThumbnailRole)
        if pix and not pix.isNull():
            painter.drawPixmap(fitted(area, pix.width(), pix.height()), pix, QRectF(pix.rect()))
        else:
            painter.setPen(QColor(t.text_dim))
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter,
                             "无法预览" if photo.thumbnail_status == "ERROR" else "···")
        font = QFont(option.font)
        font.setPixelSize(12)
        painter.setFont(font)
        if self.show_badges and photo.pick:
            grade = photo.pick["grade"]
            rank = photo.pick["rank"]
            tag = grade if not rank else grade + (" · 首选" if rank == 1 else " · 备选")
            if rank and "original_rank" in photo.pick:
                tag = grade + (" · 偏好首选" if rank == 1 else " · 偏好备选")
            width = QFontMetrics(font).horizontalAdvance(tag) + 14
            chip = QRectF(area.left() + 3, area.top() + 3, width, 21)
            painter.setBrush(QColor(10, 13, 18, 216))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(chip, 6, 6)
            painter.setPen(QColor(GRADE_COLORS[grade]))
            painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, tag)
        text = box.adjusted(9, box.height()-29, -9, -2)
        rating = photo.rating
        if rating:
            label = "★" * rating if box.width() >= 170 else f"{rating}★"
            painter.setPen(QColor(t.stars[rating]))
            painter.drawText(text, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, label)
            text.adjust(0, 0, -QFontMetrics(font).horizontalAdvance(label) - 7, 0)
        if self.show_names:
            painter.setPen(QColor(t.text if active else t.card_text))
            name = QFontMetrics(font).elidedText(photo.file_name, Qt.TextElideMode.ElideMiddle, int(text.width()))
            painter.drawText(text, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        painter.restore()
