from pathlib import Path

from PySide6.QtCore import QFile, QObject, QRunnable, QThreadPool, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QListWidget,
                               QListWidgetItem, QMessageBox, QVBoxLayout)

from frameflow.core.export.handoffs import Handoffs
from frameflow.core.export.service import ExportError
from frameflow.core.integrations.lightroom import LightroomError
from frameflow.paths import format_bytes
from frameflow.ui.studio import button, label


class _Result(QObject):
    finished = Signal(str)
    progress = Signal(str)


class _Recycle(QRunnable):
    def __init__(self, batches: Handoffs, expected):
        super().__init__()
        self.batches = batches
        self.expected = expected
        self.signals = _Result()

    def run(self):
        completed = 0
        try:
            if not QFile.supportsMoveToTrash():
                raise OSError("此系统不支持回收站，已保留临时副本。")
            # Preflight every selected batch before moving any files.
            for index, (folder, snapshot) in enumerate(self.expected.items(), 1):
                self.signals.progress.emit(f"正在核对副本   {index} / {len(self.expected)}")
                if self.batches.verify(folder, preserve_edits=True) != snapshot:
                    raise ExportError(f"确认后文件清单已变化，请重新检查。\n{folder.name}")
            for folder, snapshot in self.expected.items():
                if self.batches.contents(folder) != snapshot:
                    raise ExportError(f"清理期间文件清单已变化，已停止。\n{folder.name}")
                self._recycle(folder, *snapshot)
                completed += 1
        except Exception as exc:
            self.signals.finished.emit(f"已完成 {completed} / {len(self.expected)} 批。{exc}")
        else:
            count = sum(len(files) for files, _ in self.expected.values())
            message = f"已将 {completed} 批共 {count} 张 RAW 副本移到回收站。"
            if any(edits for _, edits in self.expected.values()):
                message += "编辑记录保留在各批次原目录。"
            self.signals.finished.emit(message)

    @staticmethod
    def _recycle(folder: Path, files, edits):
        if edits:
            for index, name in enumerate(files):
                if not QFile.moveToTrash(str(folder / name)):
                    raise OSError(f"本批已移走 {index} 张，剩余文件已保留。请查看 {folder.name}")
        elif not QFile.moveToTrash(str(folder)):
            raise OSError("无法移到回收站，未尝试永久删除。")
        else:
            # Lightroom may restore this exact directory on next launch.
            folder.mkdir(exist_ok=True)
        folder.with_suffix(".json").unlink(missing_ok=True)


class HandoffDialog(QDialog):
    def __init__(self, batches, parent, lightroom=None, selected=None):
        super().__init__(parent)
        self.setWindowTitle("管理 Lightroom 临时副本")
        self.setMinimumWidth(660)
        self.batches = batches
        self.lightroom = lightroom
        self.task = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.setSpacing(14)
        layout.addWidget(label("Lightroom 临时副本", "Title"))
        bar = QHBoxLayout()
        bar.addWidget(label("逐行点击可多选。只清理临时 RAW，不影响本机评星。"))
        bar.addStretch()
        self.all_batches = button("全选", self.select_all, "Flat")
        bar.addWidget(self.all_batches)
        layout.addLayout(bar)
        self.listing = QListWidget()
        self.listing.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.listing.setObjectName("Batches")
        self.listing.itemSelectionChanged.connect(self.describe)
        layout.addWidget(self.listing)
        self.info = label("")
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.status = label("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.open = button("查看文件夹", self.show_folder, "Open")
        self.reopen = button("重新打开 LR", self.open_lr, "Open", "打开已有副本，不再复制")
        self.clean = button("修完后清理…", self.recycle, "Open")
        self.stop = button("关闭", self.reject, "Primary")
        actions.addWidget(self.open)
        actions.addWidget(self.reopen)
        actions.addWidget(self.clean)
        actions.addStretch()
        actions.addWidget(self.stop)
        layout.addLayout(actions)
        self.refresh(selected=selected)

    def refresh(self, message="", selected=None):
        self.task = None
        self.listing.blockSignals(True)
        self.listing.clear()
        self.summaries = {}
        folders = self.batches.batches()
        for folder in folders:
            day, time = folder.name.split("_")[1:3]
            title = f"{day[:4]}-{day[4:6]}-{day[6:]}   {time[:2]}:{time[2:4]}:{time[4:]}"
            try:
                files, edits = self.batches.contents(folder)
                size = sum((folder / name).stat().st_size for name in files)
                self.summaries[folder] = (len(files), size, len(edits))
                title += f"     ·     {len(files)} 张 RAW     ·     {format_bytes(size)}"
                if edits:
                    title += f"     ·     {len(edits)} 个编辑记录"
            except (OSError, ValueError, ExportError) as exc:
                self.summaries[folder] = str(exc)
                title += "     ·     需核对，已保护"
            if folder.parent != self.batches.root:
                title += "     ·     旧版"
            item = QListWidgetItem(self.listing)
            item.setToolTip(str(folder))
            item.setData(Qt.ItemDataRole.UserRole, folder)
            item.setData(Qt.ItemDataRole.UserRole + 1, title)
            if folder == selected or (len(folders) == 1 and selected is None and not message):
                item.setSelected(True)
        self.listing.blockSignals(False)
        available = bool(folders)
        self.listing.setVisible(available)
        self.status.setText(message or ("修完后请先把成片另存到其他目录。还要继续修图时，请保留副本。"
                                        if available else "暂无临时副本。"))
        for widget in (self.all_batches, self.listing):
            widget.setEnabled(available)
        self.describe()
        self.stop.setEnabled(True)

    def selected_folders(self):
        return [item.data(Qt.ItemDataRole.UserRole) for item in self.listing.selectedItems()]

    def select_all(self):
        if len(self.selected_folders()) == self.listing.count():
            self.listing.clearSelection()
        else:
            self.listing.selectAll()

    def describe(self):
        for i in range(self.listing.count()):
            item = self.listing.item(i)
            prefix = "●    " if item.isSelected() else "○    "
            item.setText(prefix + item.data(Qt.ItemDataRole.UserRole + 1))
        folders = self.selected_folders()
        self.all_batches.setText("取消全选" if folders and len(folders) == self.listing.count() else "全选")
        self.clean.setEnabled(False)
        self.reopen.setEnabled(False)
        self.open.setEnabled(len(folders) == 1)
        if not folders:
            self.info.setText("请选择要管理的批次" if self.listing.count() else "")
            return
        try:
            count = size = records = 0
            for folder in folders:
                summary = self.summaries[folder]
                if isinstance(summary, str):
                    raise ExportError(summary)
                count += summary[0]
                size += summary[1]
                records += summary[2]
            text = f"已选 {len(folders)} 批   ·   {count} 张 RAW   ·   {format_bytes(size)}   ·   {records} 个编辑记录"
            if len(folders) == 1 and folder.parent != self.batches.root:
                text += "\n旧版目录。如果 LR 提示未找到文件夹，请先关闭提示，再点“重新打开 LR”。"
            self.info.setText(f"{text}\n{folder}" if len(folders) == 1 else text)
            self.reopen.setEnabled(len(folders) == 1 and self.lightroom is not None)
            self.clean.setEnabled(True)
        except (OSError, ValueError, ExportError) as exc:
            self.info.setText(f"{exc}\n{folder}")

    def open_lr(self):
        folder, = self.selected_folders()
        try:
            self.batches.contents(folder)
            self.lightroom.open_paths([folder])
            self.status.setText("已请求打开已有副本。请核对 LR 本地视图，不会重复复制。")
        except (OSError, ValueError, ExportError, LightroomError) as exc:
            self.status.setText(f"无法打开本批照片 · {exc}")

    def show_folder(self):
        folder, = self.selected_folders()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def recycle(self):
        folders = self.selected_folders()
        if not folders or self.task:
            return
        try:
            expected = {folder: self.batches.contents(folder) for folder in folders}
        except (OSError, ValueError, ExportError) as exc:
            self.status.setText(str(exc))
            return
        confirm = QMessageBox(self)
        confirm.setWindowTitle("确认临时副本已独立保存")
        confirm.setIcon(QMessageBox.Icon.Warning)
        count = sum(len(files) for files, _ in expected.values())
        records = sum(len(edits) for _, edits in expected.values())
        confirm.setText(f"将选中的 {len(folders)} 批共 {count} 张 RAW 副本移到回收站？")
        names = "\n".join(folder.name for folder in folders)
        if len(folders) > 4:
            confirm.setDetailedText(names)
            names = "展开详细信息可核对所选批次。"
        confirm.setInformativeText(
            f"{names}\n\n请确认原片和需要的成片已另存，且 Lightroom 不再使用这些目录。"
            "清理后无法从这些目录继续修图。不会改动 SD 卡、其他导出目录或 FrameFlow 评星。"
            + (f"\n\n将保留 {records} 个编辑记录。再次编辑仍需要匹配的 RAW。" if records else "")
        )
        proceed = confirm.addButton("确认不再需要，移到回收站", QMessageBox.ButtonRole.DestructiveRole)
        keep = confirm.addButton("保留副本", QMessageBox.ButtonRole.RejectRole)
        confirm.setDefaultButton(keep)
        confirm.setEscapeButton(keep)
        confirm.exec()
        if confirm.clickedButton() != proceed:
            return
        self.task = _Recycle(self.batches, expected)
        for widget in (self.open, self.reopen, self.clean, self.listing, self.all_batches, self.stop):
            widget.setEnabled(False)
        self.status.setText("正在核对文件清单与内容…")
        self.task.signals.progress.connect(self.status.setText)
        self.task.signals.finished.connect(self.refresh)
        QThreadPool.globalInstance().start(self.task)

    def reject(self):
        if self.task is None:
            super().reject()
