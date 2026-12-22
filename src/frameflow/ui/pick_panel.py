from PySide6.QtCore import QRunnable, QThreadPool, Signal, Qt
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from frameflow.ai.picks import PickRun
from frameflow.core.tasks.ai_task import AISignals
from frameflow.ui.dialogs.pick_dialog import PickDialog
from frameflow.ui.studio import CheckBox, button, label
from frameflow.ui.preferences import GRADES, GRADE_INKS


class PickTask(QRunnable):
    def __init__(self, run):
        super().__init__()
        self.job = run
        self.signals = AISignals()

    def run(self):
        self.signals.finished.emit(self.job.run(self.signals.progress.emit))


class PickPanel(QWidget):
    changed = Signal()
    completed = Signal(str)
    rating_requested = Signal()
    clear_requested = Signal()

    def __init__(self, context, start):
        super().__init__()
        self.context = context
        self.task = None
        self.grade = ""
        self.project_id = ""
        self.available = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 3)
        layout.setSpacing(6)
        header = QHBoxLayout()
        header.addWidget(label("  智能选片", "Section"))
        header.addStretch()
        self.clear = button("清除结果…", self.clear_requested.emit, "ClearPicks",
                            "仅清除本机 AI 选片结果，保留照片和已有星级")
        self.clear.setAccessibleName("清除 AI 结果")
        self.clear.hide()
        self.clear.setEnabled(False)
        header.addWidget(self.clear)
        layout.addLayout(header)
        self.start = button("AI 选片", start, "Open")
        self.start.setEnabled(False)
        layout.addWidget(self.start)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        layout.addWidget(self.bar)
        self.info = label("")
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        self.info.setWordWrap(True)
        self.info.hide()
        layout.addWidget(self.info)
        self.buttons = {}
        self.controls = QWidget()
        col = QVBoxLayout(self.controls)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(7)
        row = QHBoxLayout()
        row.setSpacing(4)
        for grade, ink in zip(GRADES, GRADE_INKS):
            b = button(grade, lambda g=grade: self.toggle(g), "Flat")
            b.setCheckable(True)
            b.setProperty("role", "grade")
            b.setProperty("stars", str(ink))
            b.setMinimumHeight(48)
            self.buttons[grade] = b
            row.addWidget(b, 1)
        col.addLayout(row)
        self.best = CheckBox("每组仅看优选")
        self.best.setToolTip("只折叠可比较组中的其他照片，保留单照、未分析和不同人物或环节。")
        self.best.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.best.clicked.connect(lambda: self.changed.emit())
        col.addWidget(self.best)
        layout.addWidget(self.controls)
        self.controls.hide()
        self.rate = button("AI 自动评星…", self.rating_requested.emit, "Open", "请先完成 AI 选片")
        self.rate.setEnabled(False)
        layout.addWidget(self.rate)

    def toggle(self, grade):
        self.grade = "" if self.grade == grade else grade
        for name, b in self.buttons.items():
            b.setChecked(name == self.grade)
        self.changed.emit()

    def reset(self):
        self.grade = ""
        self.best.setChecked(False)
        for b in self.buttons.values():
            b.setChecked(False)

    def matches(self, photo):
        p = photo.pick
        if self.grade and (not p or p["grade"] != self.grade):
            return False
        return not (self.best.isChecked() and p and len(p["members"]) > 1
                    and not p["mixed"] and not p["rank"])

    def update_counts(self, photos, busy):
        counts = {g: 0 for g in self.buttons}
        for photo in photos:
            if photo.pick:
                counts[photo.pick["grade"]] += 1
        for g, b in self.buttons.items():
            b.setText(f"{g}\n{counts[g]}")
        has_picks = any(counts.values())
        self.controls.setVisible(has_picks)
        self.available = bool(photos) and not busy
        self.start.setEnabled(bool(self.task) or self.available)
        self.clear.setVisible(has_picks)
        self.clear.setEnabled(has_picks and not busy and not self.task)
        self.rate.setEnabled(has_picks and not busy and not self.task)
        self.rate.setToolTip("按 AI 结果填入未评分的照片，可预览并整批撤销"
                             if has_picks else "请先完成 AI 选片")

    def launch(self, project, photos, selected):
        if self.task:
            self.cancel()
            return
        if not project or not photos or not self.available:
            return
        dialog = PickDialog(photos, [p for p in photos if p.id in selected], self.window())
        if not dialog.exec():
            return
        run = PickRun(self.context.database, self.context.thumbnail_generator,
                      project, dialog.photos, dialog.options)
        self.task = PickTask(run)
        self.task.signals.progress.connect(self.progress)
        self.task.signals.finished.connect(self.finish)
        self.project_id = project.id
        self.start.setText("取消 AI 选片")
        self.rate.setEnabled(False)
        self.clear.setEnabled(False)
        self.bar.setRange(0, len(dialog.photos))
        self.bar.setValue(0)
        self.bar.show()
        self.info.setText("正在本机分组…")
        self.info.show()
        QThreadPool.globalInstance().start(self.task)

    def progress(self, n, total, message):
        if self.task and not self.task.job.cancelled.is_set():
            self.bar.setValue(n)
            self.info.setText(f"{n} / {total}   ·   {message}")

    def finish(self, summary):
        self.task = None
        self.bar.hide()
        self.clear.setEnabled(self.available and not self.clear.isHidden())
        self.rate.setEnabled(self.clear.isEnabled())
        self.start.setText("AI 选片")
        self.start.setEnabled(self.available)
        status = f"完成 {summary.done} 张 · ¥{summary.cost:.4f}"
        if summary.cached:
            status += f"\n复用缓存 {summary.cached} 张"
        if summary.refined:
            status += f" · 复查 {summary.refined} 张"
        if summary.skipped:
            status += f"\n跳过 {summary.skipped} 张，请重新扫描"
        if summary.invalid:
            status += f"\n{summary.invalid} 张返回异常，未更新建议"
        if summary.unscored:
            status += f"\n{summary.unscored} 张缺少分项评分，仅显示普通建议"
        if summary.message:
            status += "\n" + summary.message
        self.info.setText(status)
        self.completed.emit(self.project_id)

    def cancel(self):
        if self.task:
            self.task.job.cancelled.set()
            self.info.setText("已停止后续请求，等待当前请求结束…")
