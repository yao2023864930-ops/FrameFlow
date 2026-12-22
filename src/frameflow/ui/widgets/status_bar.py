from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QWidget

from frameflow.ui.theme.tokens import ThemeTokens
from frameflow.paths import format_bytes


class StatusBar(QFrame):
    cancel_requested = Signal()

    def __init__(self, tokens: ThemeTokens, parent=None):
        super().__init__(parent)
        self.tokens = tokens
        self.setObjectName("Chip")
        self.setFixedHeight(36)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 14, 0)
        layout.setSpacing(14)

        self.count_label = QLabel("0 张照片")
        self.count_label.setObjectName("Muted")
        self.selection_label = QLabel("当前选中 0 · 已保留 0 · 已排除 0")
        self.selection_label.setObjectName("Muted")
        self.status_label = QLabel("就绪")
        self.status_label.setObjectName("Dim")
        self.cache_label = QLabel("")
        self.cache_label.setObjectName("Dim")

        self.progress = QProgressBar()
        self.progress.setFixedWidth(150)
        self.progress.setTextVisible(False)
        self.progress.hide()

        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("Ghost")
        self.cancel_button.setFixedHeight(24)
        self.cancel_button.hide()
        self.cancel_button.clicked.connect(self.cancel_requested)

        self.effects_button = QPushButton("效果：完整")
        self.effects_button.setObjectName("Ghost")
        self.effects_button.setFixedHeight(24)
        self.effects_button.setToolTip("切换面板边界的渐变模糊强度")

        layout.addWidget(self.count_label)
        layout.addWidget(self.selection_label)
        layout.addWidget(self.progress)
        layout.addWidget(self.status_label)
        layout.addWidget(self.cache_label)
        layout.addStretch(1)
        layout.addWidget(self.cancel_button)
        layout.addWidget(self.effects_button)

    def set_counts(self, total: int, selected: int, kept: int = 0, rejected: int = 0) -> None:
        self.count_label.setText(f"{total} 张照片")
        self.selection_label.setText(f"当前选中 {selected} · 已保留 {kept} · 已排除 {rejected}")

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def set_cache(self, text: str) -> None:
        self.cache_label.setText(text)

    def set_progress(self, current: int, total: int, text: str = "") -> None:
        if total <= 0:
            self.progress.hide()
            if text:
                self.status_label.setText(text)
            return
        self.progress.show()
        self.progress.setMaximum(total)
        self.progress.setValue(min(current, total))
        self.status_label.setText(text or f"{current}/{total}")

    def clear_progress(self, text: str = "就绪") -> None:
        self.progress.hide()
        self.status_label.setText(text)
        self.cancel_button.hide()

    def set_scanning(self, scanning: bool) -> None:
        self.cancel_button.setVisible(scanning)
        if not scanning:
            self.progress.hide()
