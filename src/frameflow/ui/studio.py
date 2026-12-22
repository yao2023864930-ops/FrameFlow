from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QListView, QPushButton, QSizePolicy,
    QStyle, QStyledItemDelegate, QStyleOptionButton, QWidget,
)
from frameflow.ui.theme.appearance import theme_of


class ElidedLabel(QLabel):
    """Keep full text available to accessibility and the photo details view."""
    def __init__(self, text="", kind="Muted", mode=Qt.TextElideMode.ElideRight):
        super().__init__(text)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setObjectName(kind)
        self.mode = mode

    def minimumSizeHint(self):
        return QSize(1, super().minimumSizeHint().height())

    def paintEvent(self, event):
        if self.fontMetrics().horizontalAdvance(self.text()) <= self.contentsRect().width():
            return super().paintEvent(event)
        painter = QPainter(self)
        rect = self.contentsRect()
        value = self.fontMetrics().elidedText(self.text(), self.mode, rect.width())
        painter.setPen(self.palette().windowText().color())
        painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, value)
        painter.end()


class ComboBox(QComboBox):
    """One rounded surface at any DPI. Qt still handles focus, keys and the popup."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(34)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setView(QListView())
        self.setItemDelegate(QStyledItemDelegate(self))
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)

    def sizeHint(self):
        fm = self.fontMetrics()
        width = max((fm.horizontalAdvance(self.itemText(i)) for i in range(self.count())), default=46)
        return QSize(width + 46, max(34, fm.height() + 12))

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, event):
        theme = theme_of(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        focus = self.hasFocus() or self.view().isVisible()
        painter.setBrush(QColor(theme.surface_hover if self.isEnabled() and self.underMouse() else theme.control))
        painter.setPen(QPen(QColor(theme.emphasis if focus else theme.border_strong), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 8, 8)
        rect = self.rect().adjusted(11, 0, -30, 0)
        painter.setPen(QColor(theme.text if self.isEnabled() else theme.text_dim))
        title = self.fontMetrics().elidedText(self.currentText(), Qt.TextElideMode.ElideRight, rect.width())
        painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, title)
        painter.setPen(QPen(QColor(theme.text_muted), 1.65, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        x, y = self.width() - 16, self.height() / 2
        painter.drawPolyline(QPolygonF([QPointF(x-4, y-1.8), QPointF(x, y+2), QPointF(x+4, y-1.8)]))
        painter.end()

    def wheelEvent(self, event):
        if self.view().isVisible() or self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class CheckBox(QCheckBox):
    def __init__(self, title, parent=None):
        super().__init__(title, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.isChecked():
            return
        options = QStyleOptionButton()
        self.initStyleOption(options)
        rect = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, options, self)
        t = theme_of(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(QRectF(rect).center())
        painter.setPen(QPen(QColor(t.primary_text if self.isEnabled() else t.text_muted),
                            1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.drawPolyline(QPolygonF([QPointF(-3.7, 0), QPointF(-1, 2.8), QPointF(3.8, -2.7)]))
        painter.end()


def label(text, kind="Muted"):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(kind)
    return widget


def button(text, fn, kind="Flat", tip=""):
    b = QPushButton(text)
    b.setObjectName(kind)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setToolTip(tip)
    b.setAutoDefault(False)
    if not text and tip:
        b.setAccessibleName(tip)
    b.clicked.connect(lambda: fn())
    return b


def bar(name):
    w = QWidget()
    w.setObjectName(name)
    row = QHBoxLayout(w)
    row.setContentsMargins(15, 10, 15, 10)
    row.setSpacing(8)
    return w, row
