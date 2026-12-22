from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from frameflow.core.analysis.grouping import GroupService
from frameflow.db.repository import PhotoRepository
from frameflow.paths import AppPaths
from frameflow.ui.theme.tokens import ThemeTokens


class GroupBrowserDialog(QDialog):
    def __init__(
        self,
        groups: GroupService,
        photos: PhotoRepository,
        paths: AppPaths,
        tokens: ThemeTokens,
        parent: QWidget | None = None,
        focus_group_id: int | None = None,
    ):
        super().__init__(parent)
        self.groups = groups
        self.photos = photos
        self.paths = paths
        self.tokens = tokens
        self.focus_group_id = focus_group_id
        self._records = []
        self.setWindowTitle("FrameFlow · 分组浏览")
        self.resize(980, 620)
        self.setStyleSheet(
            f"QDialog {{ background: {tokens.surface}; }}"
            f"QListWidget {{ background: {tokens.surface_elevated}; border: 1px solid {tokens.border};"
            f" border-radius: 10px; outline: none; }}"
            f"QListWidget::item {{ padding: 6px; }}"
            f"QListWidget::item:selected {{ background: {tokens.surface_hover}; color: {tokens.text}; }}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        title = QLabel("分组浏览")
        title.setObjectName("Title")
        layout.addWidget(title)
        hint = QLabel("选择多个组可合并；在右侧选择成员后可移出或拆分。人工调整的组不会再被自动重建覆盖。")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        self.group_list = QListWidget()
        self.group_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.group_list.setMinimumWidth(260)
        self.member_list = QListWidget()
        self.member_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.member_list.setViewMode(QListWidget.ViewMode.ListMode)
        self.member_list.setIconSize(QSize(72, 72))
        self.member_list.setSpacing(2)
        splitter.addWidget(self.group_list)
        splitter.addWidget(self.member_list)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([300, 640])
        layout.addWidget(splitter, 1)

        actions = QHBoxLayout()
        actions.setSpacing(7)
        self.merge_button = QPushButton("合并选中组")
        self.remove_button = QPushButton("移出选中成员")
        self.split_button = QPushButton("拆分选中成员")
        self.close_button = QPushButton("关闭")
        for button in (self.merge_button, self.remove_button, self.split_button, self.close_button):
            button.setFixedHeight(28)
            actions.addWidget(button)
        actions.addStretch(1)
        layout.addLayout(actions)
        self.status = QLabel("")
        self.status.setObjectName("Muted")
        layout.addWidget(self.status)

        self.group_list.currentItemChanged.connect(self._on_group_changed)
        self.group_list.itemSelectionChanged.connect(self._update_action_state)
        self.member_list.itemSelectionChanged.connect(self._update_action_state)
        self.merge_button.clicked.connect(self._merge)
        self.remove_button.clicked.connect(self._remove)
        self.split_button.clicked.connect(self._split)
        self.close_button.clicked.connect(self.accept)
        self.refresh()

    def refresh(self, select_group_id: int | None = None) -> None:
        selected_ids = {
            item.data(Qt.ItemDataRole.UserRole)
            for item in self.group_list.selectedItems()
            if item.data(Qt.ItemDataRole.UserRole) is not None
        }
        self.group_list.blockSignals(True)
        self.group_list.clear()
        self._records = self.groups.list_groups(self._project_id())
        for group in self._records:
            suffix = " · 人工" if group.user_modified else ""
            first = f" · {group.members[0].relative_path}" if group.members else ""
            item = QListWidgetItem(f"{group.group_name}{first}{suffix}")
            item.setToolTip(first.lstrip(" · "))
            item.setData(Qt.ItemDataRole.UserRole, group.id)
            self.group_list.addItem(item)
        self.group_list.blockSignals(False)

        target = select_group_id or self.focus_group_id
        row = 0
        for index, group in enumerate(self._records):
            if group.id == target:
                row = index
                break
        if self._records:
            self.group_list.setCurrentRow(row)
            for index in range(self.group_list.count()):
                item = self.group_list.item(index)
                if item.data(Qt.ItemDataRole.UserRole) in selected_ids:
                    item.setSelected(True)
            self._on_group_changed(self.group_list.currentItem(), None)
        else:
            self.member_list.clear()
            self.status.setText("尚未生成分组，请先运行本地分析。")
        self._update_action_state()

    def _project_id(self) -> str:
        # All groups shown must belong to one project; use the first record.
        if self._records:
            return self._records[0].project_id
        parent = self.parent()
        current = getattr(parent, "_current_project", None)
        return current.id if current is not None else ""

    def _current_group(self):
        item = self.group_list.currentItem()
        if item is None:
            return None
        group_id = item.data(Qt.ItemDataRole.UserRole)
        return next((group for group in self._records if group.id == group_id), None)

    def _on_group_changed(self, _current, _previous) -> None:
        group = self._current_group()
        self.member_list.clear()
        if group is None:
            self.status.setText("")
            return
        for member in group.members:
            photo = self.photos.get(member.photo_id)
            prefix = "★ " if member.is_ai_recommended else ""
            item = QListWidgetItem(prefix + member.relative_path)
            item.setToolTip("AI 建议优先保留" if member.is_ai_recommended else member.relative_path)
            item.setData(Qt.ItemDataRole.UserRole, member.photo_id)
            if photo is not None and photo.thumbnail_path:
                thumb = self.paths.cache_dir / photo.thumbnail_path
                if thumb.exists():
                    pixmap = QPixmap(str(thumb))
                    if not pixmap.isNull():
                        item.setIcon(QIcon(pixmap))
            self.member_list.addItem(item)
        self.status.setText(f"{group.group_name} · {len(group.members)} 张")

    def _update_action_state(self) -> None:
        self.merge_button.setEnabled(len(self.group_list.selectedItems()) >= 2)
        has_members = self.member_list.count() > 0
        self.remove_button.setEnabled(has_members)
        self.split_button.setEnabled(has_members)

    def _selected_member_ids(self) -> list[int]:
        return [
            int(item.data(Qt.ItemDataRole.UserRole))
            for item in self.member_list.selectedItems()
            if item.data(Qt.ItemDataRole.UserRole) is not None
        ]

    def _merge(self) -> None:
        group_ids = [
            int(item.data(Qt.ItemDataRole.UserRole))
            for item in self.group_list.selectedItems()
            if item.data(Qt.ItemDataRole.UserRole) is not None
        ]
        if len(group_ids) < 2:
            self.status.setText("请至少选择两个组再合并。")
            return
        new_id = self.groups.merge_groups(group_ids)
        self.status.setText("已合并分组。" if new_id else "合并失败：组不存在。")
        self.refresh(select_group_id=new_id)

    def _remove(self) -> None:
        group = self._current_group()
        member_ids = self._selected_member_ids()
        if group is None or not member_ids:
            self.status.setText("请在右侧选择要移出的成员。")
            return
        removed = self.groups.remove_members(group.id, member_ids)
        self.status.setText(f"已移出 {removed} 张照片。")
        self.refresh(select_group_id=group.id)

    def _split(self) -> None:
        group = self._current_group()
        member_ids = self._selected_member_ids()
        if group is None or not member_ids:
            self.status.setText("请在右侧选择要拆分的成员。")
            return
        new_id = self.groups.split_group(group.id, member_ids)
        self.status.setText("已拆分出新组。" if new_id else "拆分失败。")
        self.refresh(select_group_id=new_id or group.id)

    def showEvent(self, event) -> None:  # noqa: N802
        self.refresh()
        super().showEvent(event)
