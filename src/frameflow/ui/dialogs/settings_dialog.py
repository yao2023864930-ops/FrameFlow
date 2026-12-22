"""Settings stay staged until Save. Only appearance is previewed on the main window."""
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QColorDialog, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QSlider, QStackedWidget, QVBoxLayout, QWidget,
)

from frameflow import __version__
from frameflow.ui.dialogs.learning_page import LearningPage
from frameflow.ui.dialogs.pick_dialog import budget_field, model_field
from frameflow.ui.dialogs.qwen_key_dialog import QwenKeyDialog
from frameflow.ui.dialogs.ratings_dialog import GradeMap
from frameflow.ui.icons import icon, logo, set_icon
from frameflow.ui.photo_grid.delegate import NOTES
from frameflow.ui.preferences import Preferences, SORTS
from frameflow.ui.studio import CheckBox, ComboBox, button, label
from frameflow.ui.theme.appearance import ACCENTS, MODES, ink_for, resolve, theme_of


class ThemeTile(QPushButton):
    """Small, live representation of the sidebar, workspace and accent."""
    def __init__(self, title, mode):
        super().__init__(title)
        self.setObjectName("ThemeTile")
        self.mode = mode
        self.accent = ACCENTS[0]
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setFixedHeight(110)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event):
        t = theme_of(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(2, 2, -2, -28)
        for mode in (["light", "dark"] if self.mode == "system" else [self.mode]):
            mini = resolve(mode, self.accent)
            painter.save()
            if self.mode == "system":
                half = box.width()/2
                painter.setClipRect(QRectF(box.left() + (half if mode == "dark" else 0), box.top(),
                                           half, box.height()))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(mini.surface))
            painter.drawRoundedRect(box, 9, 9)
            inside = box.adjusted(8, 9, -8, -9)
            side = round(inside.width() * .27)
            for i in range(4):
                painter.setBrush(QColor(mini.accent if i == 1 else mini.border_strong))
                painter.drawRoundedRect(QRectF(inside.left(), inside.top()+i*12, side, 7), 3, 3)
            start = inside.left()+side+7
            painter.setBrush(QColor(mini.accent))
            painter.drawRoundedRect(QRectF(inside.right()-20, inside.top(), 20, 7), 3, 3)
            width = (inside.right()-start-5)/2
            for i in range(4):
                painter.setBrush(QColor(mini.selected if i == 0 else mini.border))
                item = QRectF(start+i%2*(width+5), inside.top()+14+i//2*23, width, 18)
                painter.drawRoundedRect(item, 3, 3)
            painter.restore()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(t.emphasis if self.isChecked() or self.hasFocus() else t.border_strong),
                            2 if self.isChecked() else 1))
        painter.drawRoundedRect(box, 9, 9)
        painter.setPen(QColor(t.text if self.isChecked() or self.underMouse() else t.text_muted))
        painter.drawText(self.rect().adjusted(0, self.height()-22, 0, 0), Qt.AlignmentFlag.AlignCenter,
                         self.text())
        painter.end()


class ColorDot(QPushButton):
    def __init__(self, color, name):
        super().__init__()
        self.setObjectName("ColorDot")
        self.color = color
        self.setToolTip(name)
        self.setAccessibleName(name)
        self.setFixedSize(30, 30)
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.color))
        p.drawEllipse(QRectF(4, 4, 22, 22))
        if self.isChecked() or self.hasFocus() or self.underMouse():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(self.color), 1.6))
            p.drawEllipse(QRectF(1.5, 1.5, 27, 27))
        if self.isChecked():
            icon("check", ink_for(self.color)).paint(p, self.rect().adjusted(6, 6, -6, -6))
        p.end()


def _block(layout, title=""):
    if title:
        layout.addWidget(label(title, "Section"))
    card = QWidget()
    card.setObjectName("Card")
    box = QVBoxLayout(card)
    box.setContentsMargins(16, 14, 16, 14)
    box.setSpacing(13)
    layout.addWidget(card)
    return box


def _line(box, title, control):
    row = QHBoxLayout()
    row.addWidget(label(title, ""))
    row.addStretch()
    row.addWidget(control)
    box.addLayout(row)


class SettingsDialog(QDialog):
    pages = (("外观", "theme"), ("通用", "general"), ("评星", "stars"), ("AI 选片", "ai"),
             ("选片偏好", "learning"), ("快捷键", "keyboard"), ("关于", "about"))

    def __init__(self, parent, prefs: Preferences, page=0):
        super().__init__(parent)
        self.setWindowTitle("FrameFlow 设置")
        self.setMinimumSize(716, 486)
        self.resize(762, 556)
        self.original = prefs
        self.staging = True
        self.accent = prefs.accent
        self.nav = QButtonGroup(self)
        self.stack = QStackedWidget()
        self.stack.setObjectName("PageStack")
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        rail = QWidget()
        rail.setObjectName("SettingsRail")
        rail.setFixedWidth(172)
        root.addWidget(rail)
        side = QVBoxLayout(rail)
        side.setSpacing(5)
        side.setContentsMargins(13, 21, 13, 16)
        side.addWidget(label("  设置", "Title"))
        side.addSpacing(11)
        for i, (title, _) in enumerate(self.pages):
            b = button("  " + title, lambda index=i: self.stack.setCurrentIndex(index), "Row")
            b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            b.setCheckable(True)
            self.nav.addButton(b, i)
            side.addWidget(b)
        side.addStretch()
        side.addWidget(label(f"  FrameFlow  {__version__}"))
        column = QVBoxLayout()
        column.setSpacing(0)
        root.addLayout(column, 1)
        column.addWidget(self.stack, 1)
        self.appearance_page()
        self.general_page()
        self.ratings_page()
        self.ai_page()
        self.learning = LearningPage(parent.profile_loader)
        learning_layout = self._page()
        learning_layout.addWidget(self.learning)
        learning_layout.addStretch()
        self.shortcuts_page()
        self.about_page()
        footer = QWidget()
        footer.setObjectName("Dock")
        actions = QHBoxLayout(footer)
        actions.setContentsMargins(18, 12, 22, 12)
        self.reset = button("恢复默认设置", lambda: self.load(Preferences()), "Flat",
                            "恢复各页的默认选项。点击保存后生效，不会清空评星、AI 结果或密钥。")
        actions.addWidget(self.reset)
        actions.addStretch()
        self.cancel = button("取消", self.reject, "Open")
        self.save = button("保存设置", self.accept, "Primary")
        self.save.setDefault(True)
        actions.addWidget(self.cancel)
        actions.addWidget(self.save)
        column.addWidget(footer)
        self.nav.button(page).setChecked(True)
        self.stack.setCurrentIndex(page)
        self.load(prefs)

    def _page(self):
        container = QScrollArea()
        container.setWidgetResizable(True)
        container.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        container.setObjectName("PageScroll")
        page = QWidget()
        page.setObjectName("Page")
        container.setWidget(page)
        layout = QVBoxLayout(page)
        layout.setSpacing(12)
        layout.setContentsMargins(24, 21, 24, 16)
        layout.addWidget(label(self.pages[self.stack.count()][0], "Title"))
        self.stack.addWidget(container)
        return layout

    def appearance_page(self):
        layout = self._page()
        layout.addWidget(label("选择主题，主窗口会同步预览。取消即可还原。"))
        options = QHBoxLayout()
        options.setSpacing(12)
        self.modes = QButtonGroup(self)
        for i, title in enumerate(("深色", "浅色", "跟随系统")):
            tile = ThemeTile(title, MODES[i])
            self.modes.addButton(tile, i)
            options.addWidget(tile, 1)
        self.modes.idClicked.connect(self.preview)
        layout.addLayout(options)
        row = QHBoxLayout()
        row.setSpacing(5)
        row.addWidget(label("强调色", "Bold"))
        row.addSpacing(4)
        self.dots = []
        for color, name in zip(ACCENTS, ("蓝色", "紫色", "玫红", "朱红", "橙色", "绿色", "青色")):
            dot = ColorDot(color, name)
            dot.clicked.connect(lambda checked, c=color: self.set_color(c))
            row.addWidget(dot)
            self.dots.append(dot)
        row.addStretch()
        self.custom = button("", self.choose_color, "Open", "自定义强调色")
        row.addWidget(self.custom)
        layout.addLayout(row)
        box = _block(layout, "照片显示")
        self.names = CheckBox("在缩略图下显示文件名")
        self.badges = CheckBox("在缩略图上显示 AI 建议")
        self.black = CheckBox("大图使用纯黑背景")
        for item in (self.names, self.badges, self.black):
            box.addWidget(item)
            item.toggled.connect(self.preview)
        layout.addStretch()

    def general_page(self):
        layout = self._page()
        box = _block(layout, "浏览")
        self.restore = CheckBox("启动时打开上次的照片文件夹")
        box.addWidget(self.restore)
        self.sort = ComboBox()
        self.sort.addItems(SORTS)
        _line(box, "照片排序", self.sort)
        row = QHBoxLayout()
        row.addWidget(label("缩略图大小", ""))
        row.addSpacing(14)
        self.thumbnail_size = QSlider(Qt.Orientation.Horizontal)
        self.thumbnail_size.setRange(116, 560)
        self.thumbnail_size.setAccessibleName("缩略图大小")
        row.addWidget(self.thumbnail_size, 1)
        value = label("")
        value.setMinimumWidth(52)
        row.addWidget(value)
        self.thumbnail_size.valueChanged.connect(lambda n: value.setText(f"{n} px"))
        box.addLayout(row)
        box = _block(layout, "选片与导出")
        self.advance = CheckBox("单张评分后自动前进")
        self.above = CheckBox("按星级筛选时包含更高星级")
        self.remember = CheckBox("导出时沿用上次选择的星级范围")
        for c in self.advance, self.above, self.remember:
            box.addWidget(c)
        layout.addWidget(label("排序、缩略图大小和评星选项也可以在主窗口直接调整。"))
        layout.addStretch()

    def ratings_page(self):
        layout = self._page()
        box = _block(layout, "星级备注")
        self.fields = []
        for i in range(1, 6):
            row = QHBoxLayout()
            stars = label("★" * i, "Bold")
            stars.setMinimumWidth(100)
            stars.setProperty("stars", str(i))
            row.addWidget(stars)
            field = QLineEdit()
            field.setAccessibleName(f"{i} 星备注")
            field.setMaxLength(8)
            field.setPlaceholderText(NOTES[i])
            field.textChanged.connect(lambda text, n=i: self.rules.update_note(n, text.strip() or NOTES[n]))
            self.fields.append(field)
            row.addWidget(field, 1)
            box.addLayout(row)
        box.setSpacing(7)
        self.rules = GradeMap(self.original.mapping, self.original.notes)
        layout.addWidget(label("AI 自动评星规则", "Section"))
        layout.addWidget(self.rules)
        layout.addWidget(label("设为「跳过」可保留未评分状态。只有你点击应用评星时才会写入。"))
        layout.addStretch()

    def ai_page(self):
        layout = self._page()
        box = _block(layout, "千问默认选项")
        form = QFormLayout()
        form.setSpacing(11)
        self.model = model_field(self.original.model)
        self.budget = budget_field(self.original.budget)
        form.addRow("主模型", self.model)
        form.addRow("单次预算", self.budget)
        box.addLayout(form)
        self.refine = CheckBox("用千问 3.8 Flash 复查部分难选照片")
        box.addWidget(self.refine)
        note = label("预算按参考单价估算，实际用量以百炼账单为准。每次开始前可再调整。")
        note.setWordWrap(True)
        box.addWidget(note)
        box = _block(layout, "隐私与密钥")
        _line(box, "阿里云百炼（北京）", button("设置千问密钥…", self.key_dialog, "Open"))
        self.key_state = label("密钥独立保存在系统凭据管理器，更换后立即生效。")
        self.key_state.setWordWrap(True)
        box.addWidget(self.key_state)
        note = label("每次上传都需确认。只发送 JPEG 预览、序号和画质指标。画面中的人脸和文字仍可见。")
        note.setWordWrap(True)
        box.addWidget(note)
        layout.addStretch()

    def key_dialog(self):
        if QwenKeyDialog(self).exec():
            self.key_state.setText("密钥已保存在系统凭据管理器，已生效。")

    def shortcuts_page(self):
        layout = self._page()
        for title, pairs in (
            ("浏览", (("打开文件夹", "Ctrl + O"), ("切换网格与大图", "空格 / 双击缩略图"),
                    ("前后翻片", "←   →"), ("缩放网格", "Ctrl + 滚轮"),
                    ("缩放大图", "滚轮 / 双击"), ("拍摄信息与 AI 分项评分", "I"))),
            ("选片", (("评星 / 清除", "1 – 5  /  0"), ("撤销上一批评星", "Ctrl + Z"),
                    ("全选 / 反选", "Ctrl + A  /  Ctrl + I"), ("导出", "Ctrl + E"))),
            ("窗口", (("全屏 / 隐藏面板", "F  /  Tab"), ("返回", "Esc"), ("设置", "Ctrl + ,"))),
        ):
            box = _block(layout, title)
            box.setSpacing(7)
            for name, key in pairs:
                _line(box, name, label(key, "Bold"))
        layout.addStretch()

    def about_page(self):
        layout = self._page()
        brand = QHBoxLayout()
        brand.setSpacing(14)
        mark = QLabel()
        mark.setPixmap(logo(72))
        brand.addWidget(mark)
        info = QVBoxLayout()
        info.setSpacing(2)
        info.addWidget(label("FrameFlow", "Hero"))
        info.addWidget(label(f"版本 {__version__}    ·    RAW 照片选片工具"))
        brand.addLayout(info)
        brand.addStretch()
        layout.addLayout(brand)
        box = _block(layout, "本版更新")
        box.addWidget(label("从你的手动评星中学习，调整相似照片的首选与备选。", ""))
        box.addWidget(label("在「选片偏好」里查看权重、调整强度、暂停或重置学习。", ""))
        box = _block(layout, "本机数据")
        paths = self.parentWidget().context.paths
        folder = label(str(paths.data_dir))
        folder.setWordWrap(True)
        folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(folder)
        actions = QHBoxLayout()
        for name, path in (("数据目录", paths.data_dir), ("缓存目录", paths.cache_dir),
                           ("日志目录", paths.logs_dir)):
            actions.addWidget(button(name, lambda p=path: self.open_dir(p), "Open"))
        box.addLayout(actions)
        self.local_note = label("评星保存在本机。FrameFlow 不会修改存储卡和照片原件。")
        self.local_note.setWordWrap(True)
        box.addWidget(self.local_note)
        layout.addStretch()

    def open_dir(self, path: Path):
        if not path.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.local_note.setText(f"无法打开目录，请检查路径 {path}")

    def load(self, prefs):
        self.staging = True
        self.modes.button(MODES.index(prefs.mode)).setChecked(True)
        self.names.setChecked(prefs.show_names)
        self.badges.setChecked(prefs.show_badges)
        self.black.setChecked(prefs.black_canvas)
        self.restore.setChecked(prefs.restore)
        self.advance.setChecked(prefs.advance)
        self.above.setChecked(prefs.above)
        self.remember.setChecked(prefs.remember_export)
        self.thumbnail_size.setValue(prefs.size)
        self.sort.setCurrentIndex(prefs.sort)
        for i, field in enumerate(self.fields, 1):
            field.setText(prefs.notes[i])
        for field, value in zip(self.rules.fields, prefs.mapping):
            field.setCurrentIndex(value)
        self.model.setCurrentIndex(self.model.findData(prefs.model))
        self.budget.setValue(prefs.budget)
        self.refine.setChecked(prefs.refine)
        self.learning.load(prefs)
        self.staging = False
        self.set_color(prefs.accent)

    def choose_color(self):
        color = QColorDialog.getColor(QColor(self.accent), self, "自定义强调色")
        if color.isValid():
            self.set_color(color.name().upper())

    def set_color(self, color):
        self.accent = color
        for dot in self.dots:
            dot.setChecked(dot.color.lower() == color.lower())
        self.custom.setText(f"自定义  {color.upper()}")
        for tile in self.modes.buttons():
            tile.accent = color
            tile.update()
        self.preview()

    def preview(self, *_):
        if self.staging:
            return
        self.parentWidget().apply_appearance(self.values())
        for i, (_, name) in enumerate(self.pages):
            set_icon(self.nav.button(i), name, theme_of(self).text_muted, 17)

    def values(self):
        return replace(
            self.original,
            mode=MODES[self.modes.checkedId()], accent=self.accent, show_names=self.names.isChecked(),
            show_badges=self.badges.isChecked(), black_canvas=self.black.isChecked(),
            restore=self.restore.isChecked(), advance=self.advance.isChecked(), above=self.above.isChecked(),
            size=self.thumbnail_size.value(), sort=self.sort.currentIndex(), remember_export=self.remember.isChecked(),
            notes=(NOTES[0], *(field.text().strip() or NOTES[i] for i, field in enumerate(self.fields, 1))),
            mapping=self.rules.mapping, model=self.model.currentData(), budget=self.budget.value(),
            refine=self.refine.isChecked(),
            learning=self.learning.enabled.isChecked(), strength=self.learning.strength.value(),
        )

    def accept(self):
        if self.learning.reset_pending:
            try:
                self.parentWidget().context.selections.reset_learning()
            except Exception:
                QMessageBox.warning(self, "重置失败", "暂时无法重置本机偏好。设置尚未保存，请稍后重试。")
                return
            self.parentWidget().profile_loader.reset()
        super().accept()

    def reject(self):
        self.parentWidget().apply_appearance(self.original)
        super().reject()
