from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from frameflow.core.models import PhotoRecord
from frameflow.ui.photo_grid.model import PhotoListModel
from frameflow.ui.photo_grid.view import PhotoGridView
from frameflow.ui.theme.tokens import ThemeTokens
from frameflow.ui.widgets.edge_blur import EdgeBlur
from frameflow.ui.widgets.rounded_panel import RoundedPanel


class GridPanel(RoundedPanel):
    open_folder_requested = Signal()
    rescan_requested = Signal()
    filters_changed = Signal()
    keep_requested = Signal()
    reject_requested = Signal()
    undecided_requested = Signal()
    undo_requested = Signal()

    def __init__(self, model: PhotoListModel, tokens: ThemeTokens, parent=None):
        super().__init__("Panel", parent)
        self.tokens = tokens
        self.setMinimumWidth(420)
        self._effect_enabled = True
        self._reduced = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(10)
        title = QLabel("照片")
        title.setObjectName("Title")
        header.addWidget(title)
        self.count_label = QLabel("0 张")
        self.count_label.setObjectName("Muted")
        header.addWidget(self.count_label)
        header.addStretch(1)

        self.slider_label = QLabel("缩略图")
        self.slider_label.setObjectName("Dim")
        header.addWidget(self.slider_label)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(110, 240)
        self.slider.setValue(150)
        self.slider.setFixedWidth(110)
        self.slider.setToolTip("调整缩略图大小")
        header.addWidget(self.slider)

        self.open_button = QPushButton("打开文件夹")
        self.open_button.setObjectName("Ghost")
        self.open_button.clicked.connect(self.open_folder_requested)
        header.addWidget(self.open_button)
        self.rescan_button = QPushButton("重新扫描")
        self.rescan_button.setObjectName("Primary")
        self.rescan_button.clicked.connect(self.rescan_requested)
        header.addWidget(self.rescan_button)
        layout.addLayout(header)

        filter_rows = QVBoxLayout()
        filter_rows.setContentsMargins(0, 0, 0, 0)
        filter_rows.setSpacing(6)
        filters_top = QHBoxLayout()
        filters_top.setContentsMargins(0, 0, 0, 0)
        filters_top.setSpacing(7)
        filters_bottom = QHBoxLayout()
        filters_bottom.setContentsMargins(0, 0, 0, 0)
        filters_bottom.setSpacing(7)
        self.status_filter = QComboBox()
        for label, value in (
            ("全部状态", None),
            ("未决定", "UNDECIDED"),
            ("已保留", "SELECTED"),
            ("已排除", "REJECTED"),
            ("收藏", "FAVORITE"),
        ):
            self.status_filter.addItem(label, value)
        self.rating_filter = QComboBox()
        self.rating_filter.addItem("全部评分", 0)
        for rating in range(1, 6):
            self.rating_filter.addItem(f"{rating} 星以上", rating)
        self.color_filter = QComboBox()
        self.color_filter.addItem("全部颜色", None)
        for label, value in (
            ("红", "RED"),
            ("黄", "YELLOW"),
            ("绿", "GREEN"),
            ("蓝", "BLUE"),
            ("紫", "PURPLE"),
        ):
            self.color_filter.addItem(label, value)
        self.time_filter = QComboBox()
        for label, value in (
            ("全部时间", None),
            ("今天", "today"),
            ("最近 7 天", "7d"),
            ("最近 30 天", "30d"),
        ):
            self.time_filter.addItem(label, value)
        self.sort_combo = QComboBox()
        for label, value in (
            ("时间新→旧", "capture_desc"),
            ("时间旧→新", "capture_asc"),
            ("文件名 A→Z", "name_asc"),
            ("文件名 Z→A", "name_desc"),
        ):
            self.sort_combo.addItem(label, value)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索文件名")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(140)
        for combo in (
            self.status_filter,
            self.rating_filter,
            self.color_filter,
        ):
            combo.setFixedHeight(26)
            filters_top.addWidget(combo)
        filters_top.addWidget(self.search)
        filters_top.addStretch(1)
        for combo in (
            self.time_filter,
            self.sort_combo,
        ):
            combo.setFixedHeight(26)
            filters_bottom.addWidget(combo)
        filters_bottom.addStretch(1)
        filter_rows.addLayout(filters_top)
        filter_rows.addLayout(filters_bottom)
        layout.addLayout(filter_rows)
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(240)
        self._filter_timer.timeout.connect(lambda: self.filters_changed.emit())
        self.search.textChanged.connect(lambda _text: self._filter_timer.start())
        for combo in (
            self.status_filter,
            self.rating_filter,
            self.color_filter,
            self.time_filter,
            self.sort_combo,
        ):
            combo.currentIndexChanged.connect(lambda _index: self.filters_changed.emit())

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(5)
        self.keep_button = QPushButton("保留 P")
        self.keep_button.setObjectName("Keep")
        self.reject_button = QPushButton("排除 X")
        self.reject_button.setObjectName("Reject")
        self.undecided_button = QPushButton("未决定 U")
        self.undecided_button.setObjectName("Undecided")
        self.undo_button = QPushButton("撤销")
        self.undo_button.setObjectName("Ghost")
        self.undo_button.setToolTip("撤销上一步（Ctrl+Z）")
        self.select_all_button = QPushButton("全选")
        self.select_all_button.setObjectName("Ghost")
        self.select_all_button.setToolTip("全选（Ctrl+A）")
        self.invert_button = QPushButton("反选")
        self.invert_button.setObjectName("Ghost")
        self.invert_button.setToolTip("反选（Ctrl+I）")
        self.clear_selection_button = QPushButton("清除")
        self.clear_selection_button.setObjectName("Ghost")
        self.clear_selection_button.setToolTip("清除当前选择（Esc）")
        for button in (
            self.keep_button,
            self.reject_button,
            self.undecided_button,
            self.undo_button,
            self.select_all_button,
            self.invert_button,
            self.clear_selection_button,
        ):
            button.setFixedHeight(26)
            actions.addWidget(button)
        actions.addStretch(1)
        layout.addLayout(actions)
        self.keep_button.clicked.connect(lambda: self.keep_requested.emit())
        self.reject_button.clicked.connect(lambda: self.reject_requested.emit())
        self.undecided_button.clicked.connect(lambda: self.undecided_requested.emit())
        self.undo_button.clicked.connect(lambda: self.undo_requested.emit())
        self.set_actions_enabled(False)

        self.stage = QWidget()
        self.stage.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.stack = QStackedLayout(self.stage)
        self.stack.setContentsMargins(0, 0, 0, 0)
        self.stack.setStackingMode(QStackedLayout.StackingMode.StackOne)
        self.view = PhotoGridView(model, tokens, self.stage)
        self.view.set_thumbnail_size(150)
        self.slider.valueChanged.connect(self.view.set_thumbnail_size)
        self.select_all_button.clicked.connect(self.view.select_all_photos)
        self.invert_button.clicked.connect(self.view.invert_selection)
        self.clear_selection_button.clicked.connect(self.view.clear_photo_selection)
        self.stack.addWidget(self.view)

        self.empty = QWidget(self.stage)
        empty_layout = QVBoxLayout(self.empty)
        empty_layout.setContentsMargins(30, 30, 30, 30)
        empty_layout.setSpacing(8)
        empty_layout.addStretch(1)
        empty_title = QLabel("还没有照片")
        empty_title.setObjectName("Title")
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(empty_title)
        empty_hint = QLabel("打开一个文件夹，读取照片和 EXIF；不会修改源文件。")
        empty_hint.setObjectName("Muted")
        empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_hint.setWordWrap(True)
        empty_layout.addWidget(empty_hint)
        empty_button = QPushButton("选择照片文件夹")
        empty_button.setObjectName("Primary")
        empty_button.setFixedWidth(180)
        empty_button.clicked.connect(self.open_folder_requested)
        empty_layout.addWidget(empty_button, alignment=Qt.AlignmentFlag.AlignCenter)
        empty_layout.addStretch(1)
        self.stack.addWidget(self.empty)
        self.stack.setCurrentWidget(self.empty)
        layout.addWidget(self.stage, 1)

        self.footer = QLabel("P/X/U 标记 · 1–5 评分 · F 收藏 · Ctrl+1–5 颜色 · Ctrl+Z 撤销 · 源目录只读")
        self.footer.setObjectName("Dim")
        layout.addWidget(self.footer)

        self._edge_left = EdgeBlur("left", tokens, self.stage, width=28)
        self._edge_right = EdgeBlur("right", tokens, self.stage, width=28)
        self._effect_timer = QTimer(self)
        self._effect_timer.setSingleShot(True)
        self._effect_timer.setInterval(80)
        self._effect_timer.timeout.connect(self.refresh_edge_effects)
        self.view.viewport().installEventFilter(self)
        self.view.scroll_stopped.connect(lambda: self._effect_timer.start())
        self.stack.currentChanged.connect(lambda _index: self.refresh_edge_effects())

    def eventFilter(self, watched, event):  # noqa: N802
        if watched is self.view.viewport() and event.type() == QEvent.Type.Resize:
            self._effect_timer.start()
        return super().eventFilter(watched, event)

    def set_photos(self, photos: list[PhotoRecord]) -> None:
        self.view.model().set_photos(photos)
        self.set_count(len(photos))
        self.stack.setCurrentWidget(self.view if photos else self.empty)
        self._effect_timer.start()

    def append_photos(self, photos: list[PhotoRecord]) -> None:
        self.view.model().append_photos(photos)
        self.set_count(self.view.model().rowCount())
        if photos:
            self.stack.setCurrentWidget(self.view)

    def clear(self) -> None:
        self.view.model().clear()
        self.set_count(0)
        self.stack.setCurrentWidget(self.empty)
        self._edge_left.clear()
        self._edge_right.clear()

    def set_count(self, total: int) -> None:
        self.count_label.setText(f"{total} 张")
        errors = sum(
            1
            for row in range(self.view.model().rowCount())
            if (photo := self.view.model().photo_at(row)) is not None and photo.scan_status == "ERROR"
        )
        if errors:
            self.count_label.setText(f"{total} 张 · {errors} 个读取失败")

    def filter_params(self) -> dict:
        status = self.status_filter.currentData()
        favorite_only = status == "FAVORITE"
        since = None
        time_value = self.time_filter.currentData()
        if time_value == "today":
            since = f"{date.today().isoformat()} 00:00:00"
        elif time_value == "7d":
            since = f"{(date.today() - timedelta(days=6)).isoformat()} 00:00:00"
        elif time_value == "30d":
            since = f"{(date.today() - timedelta(days=29)).isoformat()} 00:00:00"
        return {
            "status": None if favorite_only else status,
            "min_rating": int(self.rating_filter.currentData() or 0),
            "favorite_only": favorite_only,
            "color_label": self.color_filter.currentData(),
            "name_query": self.search.text().strip() or None,
            "since": since,
            "sort": self.sort_combo.currentData() or "capture_desc",
        }

    def set_actions_enabled(self, enabled: bool) -> None:
        for button in (
            self.keep_button,
            self.reject_button,
            self.undecided_button,
            self.undo_button,
            self.select_all_button,
            self.invert_button,
            self.clear_selection_button,
        ):
            button.setEnabled(enabled)

    def set_selection_hint(self, text: str) -> None:
        self.footer.setToolTip(text)

    def set_busy(self, busy: bool) -> None:
        self.open_button.setEnabled(not busy)
        self.rescan_button.setEnabled(not busy)
        self.rescan_button.setText("扫描中…" if busy else "重新扫描")
        self.set_actions_enabled(not busy)

    def set_effects_enabled(self, enabled: bool, reduced: bool = False) -> None:
        self._effect_enabled = enabled
        self._reduced = reduced
        self._edge_left.set_reduced(reduced)
        self._edge_right.set_reduced(reduced)
        if not enabled:
            self._edge_left.clear()
            self._edge_right.clear()
        else:
            self.refresh_edge_effects()

    def refresh_edge_effects(self) -> None:
        if not self._effect_enabled or self.view.model().rowCount() == 0 or not self.view.isVisible():
            self._edge_left.clear()
            self._edge_right.clear()
            return
        viewport = self.view.viewport()
        if viewport.width() <= 0 or viewport.height() <= 0:
            return
        origin = viewport.mapTo(self.stage, QPoint(0, 0))
        height = max(40, viewport.height() - 40)
        self._edge_left.setGeometry(QRect(origin.x(), origin.y() + 20, 28, height))
        self._edge_right.setGeometry(QRect(origin.x() + viewport.width() - 28, origin.y() + 20, 28, height))
        if self._reduced:
            self._edge_left.show_gradient()
            self._edge_right.show_gradient()
        else:
            strip = viewport.grab()
            self._edge_left.set_source(strip)
            self._edge_right.set_source(strip)
        self._edge_left.raise_()
        self._edge_right.raise_()
