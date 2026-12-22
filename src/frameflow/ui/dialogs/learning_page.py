"""Local preference controls. Even a confirmed reset is staged until Save."""
import math

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QSlider, QVBoxLayout, QWidget

from frameflow.ai.learning import BASE, MIN_GROUPS, Profile
from frameflow.ai.qwen import DIMENSIONS
from frameflow.ui.studio import CheckBox, button, label
from frameflow.ui.theme.appearance import theme_of


def percentages(weights):
    raw = [100 * v for v in weights]
    rounded = [math.floor(v) for v in raw]
    indices = sorted(range(len(weights)), key=lambda i: raw[i] - rounded[i], reverse=True)
    for i in indices[:100-sum(rounded)]:
        rounded[i] += 1
    return rounded


class WeightChart(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(23 * len(DIMENSIONS))
        self.set_weights(BASE, False)

    def set_weights(self, weights, active):
        self.weights = weights
        self.active = active
        self.values = percentages(weights)
        self.setAccessibleName("，".join(f"{k} {v}%" for k, v in zip(DIMENSIONS, self.values)))
        self.update()

    def paintEvent(self, event):
        t = theme_of(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = self.font()
        font.setPixelSize(12)
        painter.setFont(font)
        label_width = max(painter.fontMetrics().horizontalAdvance(k) for k in DIMENSIONS) + 20
        width = max(0, self.width() - label_width - 60)
        scale = max(.32, max(self.weights) + .03)
        middle = Qt.AlignmentFlag.AlignVCenter
        for i, name in enumerate(DIMENSIONS):
            y = i * 23
            painter.setPen(QColor(t.text))
            painter.drawText(0, y, label_width, 23, middle | Qt.AlignmentFlag.AlignLeft, name)
            painter.drawText(self.width()-52, y, 52, 23, middle | Qt.AlignmentFlag.AlignRight,
                             f"{self.values[i]}%")
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.control))
            painter.drawRoundedRect(QRectF(label_width, y+8, width, 7), 3.5, 3.5)
            painter.setBrush(QColor(t.emphasis if self.active else t.text_dim))
            painter.drawRoundedRect(QRectF(label_width, y+8, width*self.weights[i]/scale, 7), 3.5, 3.5)
            if self.active:
                x = round(label_width + BASE[i] * width / scale)
                painter.setPen(QPen(QColor(t.text_muted), 1.5))
                painter.drawLine(x, y+5, x, y+18)
        painter.end()


def _card(parent):
    widget = QWidget()
    widget.setObjectName("Card")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(16, 11, 16, 12)
    layout.setSpacing(8)
    parent.addWidget(widget)
    return layout


class LearningPage(QWidget):
    def __init__(self, loader):
        super().__init__()
        self.loader = loader
        self.reset_pending = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        box = _card(layout)
        row = QHBoxLayout()
        self.enabled = CheckBox("学习我的选片偏好")
        self.enabled.setToolTip("仅在本机学习。取消勾选会暂停学习并恢复千问的原始排序。")
        row.addWidget(self.enabled)
        row.addStretch()
        self.forget = button("重置学习…", self.toggle_reset, "ClearPicks")
        self.forget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        row.addWidget(self.forget)
        box.addLayout(row)
        self.status = label("", "Emphasis")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.note = label("")
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        row = QHBoxLayout()
        row.addWidget(label("个性化强度", ""))
        self.strength = QSlider(Qt.Orientation.Horizontal)
        self.strength.setRange(0, 100)
        self.strength.setAccessibleName("个性化强度")
        self.strength.setToolTip("调到 0% 继续积累选择，保持原始排序。")
        row.addSpacing(9)
        row.addWidget(self.strength, 1)
        self.value = label("", "Bold")
        self.value.setFixedWidth(46)
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.value)
        box.addLayout(row)
        box = _card(layout)
        heading = QHBoxLayout()
        self.title = label("基础权重", "Bold")
        heading.addWidget(self.title)
        heading.addStretch()
        self.stats = label("")
        heading.addWidget(self.stats)
        box.addLayout(heading)
        self.chart = WeightChart()
        box.addWidget(self.chart)
        self.caption = label("只调整同组首选和备选，保留 AI 等级与星级。")
        self.caption.setWordWrap(True)
        box.addWidget(self.caption)
        self.enabled.toggled.connect(self.refresh)
        self.strength.valueChanged.connect(self.refresh)
        self.loader.changed.connect(self.refresh)

    def showEvent(self, event):
        super().showEvent(event)
        self.loader.request()
        self.refresh()

    def load(self, preferences):
        self.enabled.setChecked(preferences.learning)
        self.strength.setValue(preferences.strength)
        self.refresh()

    def toggle_reset(self):
        if not self.reset_pending:
            confirm = QMessageBox(self)
            confirm.setWindowTitle("重置个人偏好")
            confirm.setText("让所有文件夹从下一次手动评星开始重新学习？")
            confirm.setInformativeText("保存设置后生效，无法撤销。已有星级、AI 结果、原片和导出副本都会保留。")
            reset = confirm.addButton("重置学习", QMessageBox.ButtonRole.DestructiveRole)
            cancel = confirm.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            confirm.setDefaultButton(cancel)
            confirm.setEscapeButton(cancel)
            confirm.exec()
            if confirm.clickedButton() is not reset:
                return
        self.reset_pending = not self.reset_pending
        self.refresh()

    def refresh(self, *_):
        profile = Profile() if self.reset_pending else self.loader.profile
        enabled = self.enabled.isChecked()
        strength = self.strength.value()
        active = enabled and profile.ready and strength > 0
        self.strength.setEnabled(enabled)
        self.value.setText(f"{strength}%")
        self.forget.setText("撤回重置" if self.reset_pending else "重置学习…")
        self.forget.setEnabled(self.reset_pending or profile.has_history or self.loader.failed)
        self.stats.setText(f"{profile.groups} 组    ·    {profile.projects} 个文件夹")
        self.stats.setToolTip(f"可用手动评星 {profile.manual} 张，来自有效组的比较 {profile.pairs} 对")
        self.title.setText("个人权重" if active else "基础权重")
        self.chart.set_weights(profile.weights(strength if enabled else 0), active)
        self.caption.setText(("细线标出基础权重。" if active else "") +
                             "只调整组内首选和备选，保留原有等级和星级。")
        note = "给同一组有分项评分的照片手动打不同星级。自动评星和未评星照片不参与学习。"
        if self.reset_pending:
            status = "保存后将从零开始"
            note = "确认重置后，现有评分将永久退出学习。点击「撤回重置」或「取消」可保留。"
        elif self.loader.failed:
            status = "暂时无法读取偏好，使用原始排序"
            note = "可以继续人工评星。稍后请重新打开本页。"
        elif self.loader.dirty:
            status = "正在汇总本机的手动评星…"
        elif not enabled:
            status = "已暂停学习和个性化排序"
            note = "保留以前的记录。暂停期间打的星不会补入学习，修改评分后该照片的旧选择也会失效。"
        elif not profile.ready:
            status = f"已积累 {profile.groups} / {MIN_GROUPS} 组，暂用原始排序"
        else:
            status = "已启用本机个性化排序" if strength else "继续学习，保持原始排序"
            note = "同组不同星级会影响后续推荐。每组总影响相同，自动评星、未评分和撤销的选择不计入。"
        self.status.setText(status)
        self.note.setText(note)
