import shutil
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QThreadPool, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFileDialog, QHBoxLayout,
                               QLineEdit, QListWidget, QProgressBar, QVBoxLayout)
from frameflow.config import RAW_EXTENSIONS
from frameflow.core.export.handoffs import Handoffs
from frameflow.ui.dialogs.handoff_dialog import HandoffDialog
from frameflow.core.export.service import ExportError
from frameflow.core.integrations.lightroom import LightroomError
from frameflow.core.tasks.export_task import ExportTask, ExportRetryTask
from frameflow.paths import format_bytes, _base_data_dir
from frameflow.ui.studio import CheckBox, ComboBox, button, label
from frameflow.ui.photo_grid.delegate import NOTES


EXPORT, EXPORT_AND_LR, TEMP_LR = range(3)


class ExportDialog(QDialog):
    def __init__(self, service, project, photos, parent, lightroom, notes=NOTES, settings=None, data_dir=None):
        super().__init__(parent)
        self.service, self.project, self.lightroom = service, project, lightroom
        self.photos = [p for p in photos if Path(p.file_name).suffix.lower() in RAW_EXTENSIONS
                       and p.scan_status != "MISSING"]
        self.settings = settings
        self.batches = Handoffs(data_dir or _base_data_dir())
        self.setWindowTitle("导出与 Lightroom")
        self.setMinimumWidth(540)
        self.task = self.plan = self.last_summary = None
        self.copied = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(13)
        layout.addWidget(label("交接方式", "Title"))
        choices = QHBoxLayout()
        self.modes = QButtonGroup(self)
        for i, title in enumerate(("仅导出", "导出后交给 Lightroom", "临时交给 Lightroom")):
            option = button(title, lambda: None, "Flat")
            option.setCheckable(True)
            option.setAutoDefault(False)
            self.modes.addButton(option, i)
            choices.addWidget(option, 1 if i == EXPORT else 2)
        self.modes.button(EXPORT).setChecked(True)
        layout.addLayout(choices)
        layout.addWidget(label(f"整个项目 · {len(self.photos)} 张 RAW    不受当前搜索和筛选影响"))
        self.levels = []
        row = QHBoxLayout()
        counts = [sum(p.rating == i for p in self.photos) for i in range(6)]
        for i in range(6):
            b = button(f"{i}★\n{counts[i]} 张", self.update_summary, "Flat", notes[i])
            b.setCheckable(True)
            b.setProperty("role", "level")
            b.setProperty("stars", str(i))
            row.addWidget(b)
            self.levels.append(b)
        layout.addLayout(row)
        shortcuts = QHBoxLayout()
        for i, name in [(0,"全部"),(1,"已评分"),(3,"≥ 3 星"),(4,"≥ 4 星"),(5,"仅五星")]:
            shortcuts.addWidget(button(name, lambda level=i: self.minimum(level)))
        layout.addLayout(shortcuts)
        self.summary = label("", "Title")
        layout.addWidget(self.summary)
        row = QHBoxLayout()
        self.target = QLineEdit(settings.value("export/parent","") if settings else "")
        self.target.setPlaceholderText("电脑上的目标文件夹")
        self.browse = button("选择…", self.choose, "Open")
        row.addWidget(self.target, 1)
        row.addWidget(self.browse)
        layout.addLayout(row)
        self.description = label("")
        self.description.setWordWrap(True)
        layout.addWidget(self.description)
        self.embed = CheckBox("将星级嵌入 NEF 副本")
        layout.addWidget(self.embed)
        self.embed_hint = label("")
        self.embed_hint.setWordWrap(True)
        layout.addWidget(self.embed_hint)
        self.lr = ComboBox()
        for app in lightroom.detect():
            self.lr.addItem(app.label, app)
        if not self.lr.count():
            self.lr.addItem("未检测到 Lightroom，请安装后重新打开此窗口", None)
        layout.addWidget(self.lr)
        self.status = label("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.failures = QListWidget()
        self.failures.hide()
        layout.addWidget(self.failures)
        actions = QHBoxLayout()
        self.folder = button("查看文件夹", self.open_folder, "Open")
        self.retry = button("重试失败项", self.retry_failed, "Open")
        self.manage = button("管理临时副本", self.manage_batches, "Flat")
        self.reopen = button("重新打开 LR", self.reopen_lr, "Open", "直接打开这批副本，不重复复制")
        self.reopen.hide()
        self.folder.hide()
        self.retry.hide()
        actions.addWidget(self.folder)
        actions.addWidget(self.manage)
        actions.addWidget(self.reopen)
        actions.addStretch()
        actions.addWidget(self.retry)
        self.stop = button("关闭", self.reject, "Open")
        actions.addWidget(self.stop)
        self.start = button("开始导出", self.start_export, "Primary")
        actions.addWidget(self.start)
        layout.addLayout(actions)
        self.shortcuts = [shortcuts.itemAt(i).widget() for i in range(shortcuts.count())]
        self.embed_requested = {EXPORT_AND_LR: True, TEMP_LR: True}
        self.embed.clicked.connect(self._toggle_embed)
        self.target.textChanged.connect(self.update_summary)
        self.modes.idClicked.connect(self.update_summary)
        self.modes.idClicked.connect(self.adjustSize)
        if settings and settings.value("export/remember", True, type=bool) and settings.value("export/ratings"):
            chosen = settings.value("export/ratings")
            for i, level in enumerate(self.levels):
                level.setChecked(str(i) in chosen)
            self.update_summary()
        else:
            self.minimum(3 if any(counts[3:]) else 1 if any(counts[1:]) else 0)
        self.adjustSize()

    @property
    def temporary(self):
        return self.modes.checkedId() == TEMP_LR

    def _toggle_embed(self, checked):
        self.embed_requested[self.modes.checkedId()] = checked
        self.update_summary()

    def manage_batches(self):
        HandoffDialog(self.batches, self, self.lightroom,
                      self.plan.target_dir if self.plan and self.temporary else None).exec()

    def minimum(self, value):
        for i, b in enumerate(self.levels):
            b.setChecked(i >= value)
        self.update_summary()

    def update_summary(self, *_):
        self.ratings = {i for i, b in enumerate(self.levels) if b.isChecked()}
        selected = [p for p in self.photos if p.rating in self.ratings]
        self.summary.setText(f"已选 {len(selected)} 张   ·   {format_bytes(sum(p.file_size for p in selected))}")
        mode = self.modes.checkedId()
        use_lr = mode != EXPORT
        self.lr.setVisible(use_lr)
        self.manage.setVisible(self.temporary)
        self.target.setVisible(not self.temporary)
        self.browse.setVisible(not self.temporary)
        self.description.setText((
            "在所选目录创建独立文件夹，只复制符合星级的 RAW。",
            "在所选目录保留副本。全部复制成功后，请求 Lightroom 打开本批文件夹。",
            "在电脑上暂存完整 RAW，所需空间与导出相同。修完图并另存成片后，"
            "可在“管理临时副本”中手动清理。"
        )[mode])
        self.start.setText(("开始导出", "导出并打开 Lightroom", "交给 Lightroom")[mode])
        self.start.setEnabled(bool(selected) and (not use_lr or self.lr.currentData() is not None)
                              and (self.temporary or bool(self.target.text().strip())))
        allow_embed = mode in (EXPORT_AND_LR, TEMP_LR)
        self.embed.setVisible(allow_embed)
        self.embed.setText("将星级嵌入 NEF 临时副本" if self.temporary else "将星级嵌入 NEF 导出副本")
        available = allow_embed and bool(selected) and all(p.file_format == "NEF" for p in selected)
        self.embed.setEnabled(available)
        self.embed.setChecked(available and self.embed_requested[mode])
        if self.embed.isChecked():
            self.embed_hint.setText("只更新副本中已有的评分数字，文件哈希可能变化。原片只读，不生成 .xmp。")
        elif allow_embed and not available and selected:
            self.embed_hint.setText("仅支持符合条件的 NEF 嵌入评分。当前选择将原样复制。")
        else:
            self.embed_hint.setText("原样复制，不写入本次星级。")
        self.status.clear()

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "选择父目录", str(Path.home()))
        if path:
            self.target.setText(path)

    def start_export(self):
        if self.task or not self.start.isEnabled():
            return
        try:
            if self.temporary:
                batch = self.batches.new_folder()
                parent = next(p for p in batch.parents if p.is_dir())
            else:
                parent = Path(self.target.text().strip()).expanduser()
                if not parent.is_absolute() or not parent.is_dir():
                    raise ExportError("请选择电脑上存在的目标文件夹")
                if self.batches.contains(parent):
                    raise ExportError("请在临时交接区以外选择长期保存目录")
                batch = parent / datetime.now().strftime("FrameFlow_%Y%m%d_%H%M%S_%f")
            self.plan = self.service.build_plan(
                self.project, self.photos, batch, "cancel", ratings=self.ratings,
                embed=self.modes.checkedId() != EXPORT and self.embed.isChecked(),
                fresh=True, flat=self.temporary,
            )
            if shutil.disk_usage(parent).free < self.plan.total_bytes:
                raise ExportError(f"空间不足，至少需要 {format_bytes(self.plan.total_bytes)}")
        except (OSError, ExportError) as exc:
            self.status.setText(str(exc))
            return
        if self.settings:
            if not self.temporary:
                self.settings.setValue("export/parent", str(parent))
            if self.settings.value("export/remember", True, type=bool):
                self.settings.setValue("export/ratings", ",".join(map(str, sorted(self.ratings))))
        self.copied = 0
        self._run(ExportTask(self.service, self.plan))

    def _run(self, task):
        self.task = task
        for w in [*self.modes.buttons(), self.manage, *self.levels, *self.shortcuts, self.target, self.browse, self.embed, self.lr, self.start]:
            w.setEnabled(False)
        self.failures.clear()
        self.failures.hide()
        self.retry.hide()
        self.folder.hide()
        self.reopen.hide()
        self.stop.setText("取消交接" if self.temporary else "取消导出")
        self.progress.show()
        self.progress.setValue(0)
        task.signals.progress.connect(self._progress)
        task.signals.finished.connect(self._finished)
        task.signals.failed.connect(self._failed)
        QThreadPool.globalInstance().start(task)

    def _progress(self, current, total, name):
        self.progress.setRange(0, total)
        self.progress.setValue(current)
        self.status.setText(f"{current} / {total}   {name}")

    def _failed(self, message):
        self.task = None
        self.stop.setText("关闭")
        for w in [*self.modes.buttons(), self.manage, *self.levels, *self.shortcuts, self.target, self.browse, self.lr]:
            w.setEnabled(True)
        self.update_summary()
        self.status.setText(message)

    def _finished(self, summary):
        summary.cancelled |= self.task.cancel_event.is_set()
        self.task = None
        self.last_summary = summary
        self.copied += summary.copied
        self.stop.setText("关闭")
        message = "临时副本" if self.temporary else "导出"
        message += "已取消" if summary.cancelled else "有失败项" if summary.failed else "完成"
        message += f"  ·  已复制 {self.copied} 张  ·  失败 {summary.failed} 张\n{self.plan.target_dir}"
        self.folder.setVisible(self.plan.target_dir.is_dir())
        if summary.failed_items:
            self.failures.show()
            self.retry.show()
            for item in summary.failed_items:
                self.failures.addItem(f"{item.relative_path}    {item.error}")
        if self.temporary:
            try:
                self.batches.record(self.plan)
            except (OSError, ExportError) as exc:
                self.status.setText(f"{message}\n无法登记临时副本，请手动核对。{exc}")
                return
            self.manage.setEnabled(not summary.failed_items)
        app = self.lr.currentData() if self.modes.checkedId() != EXPORT else None
        if app and not summary.cancelled and not summary.failed and self.copied == len(self.plan.items):
            self.result_message = message
            for widget in [self.start, self.target, self.browse, self.lr, self.embed, self.embed_hint,
                           self.description, *self.shortcuts]:
                widget.hide()
            self.reopen.show()
            if self.temporary:
                self.manage.setText("修完后清理…")
            self.reopen_lr()
            return
        self.status.setText(message)
        QTimer.singleShot(0, self, self.fit_result)

    def fit_result(self):
        self.layout().activate()
        self.resize(self.width(), self.layout().totalHeightForWidth(self.width()) + 8)

    def reopen_lr(self):
        try:
            if any(not item.target.is_file() for item in self.plan.items):
                raise LightroomError("副本缺失，请先查看文件夹。")
            self.lightroom.open_paths([self.plan.target_dir], self.lr.currentData())
            hint = "请核对 LR 中的照片。若提示未找到文件夹，点确定，等 LR 加载完再点“重新打开 LR”。"
        except (OSError, LightroomError) as exc:
            hint = f"无法打开 Lightroom · {exc}"
        self.status.setText(f"{self.result_message}\n{hint}")
        QTimer.singleShot(0, self, self.fit_result)

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.plan.target_dir)))

    def retry_failed(self):
        self._run(ExportRetryTask(self.service, self.last_summary.failed_items, "cancel"))

    def reject(self):
        if self.task:
            self.task.cancel()
            self.status.setText("正在取消…")
            return
        super().reject()
