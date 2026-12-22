"""Build a local preview. The caller commits a single confirmed selection batch."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QListWidget, QVBoxLayout, QWidget,
)

from frameflow.ui.preferences import GRADES, GRADE_INKS
from frameflow.ui.studio import CheckBox, ComboBox, button, label


class GradeMap(QWidget):
    changed = Signal()

    def __init__(self, mapping, notes):
        super().__init__()
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(10)
        layout.setVerticalSpacing(7)
        self.fields = []
        self.labels = []
        for i, grade in enumerate(GRADES):
            heading = label(grade, "Bold")
            heading.setProperty("stars", str(GRADE_INKS[i]))
            self.labels.append(heading)
            layout.addWidget(heading, 0, i)
            field = ComboBox()
            field.setAccessibleName(f"AI 评价为「{grade}」的星级")
            field.addItem("跳过")
            for stars in range(1, 6):
                field.addItem(f"{stars} 星 · {notes[stars]}")
            field.setCurrentIndex(mapping[i])
            field.currentIndexChanged.connect(lambda _: self.changed.emit())
            self.fields.append(field)
            layout.addWidget(field, 1, i)
            layout.setColumnStretch(i, 1)

    def update_note(self, stars, note):
        for field in self.fields:
            field.setItemText(stars, f"{stars} 星 · {note}")

    @property
    def mapping(self):
        return tuple(b.currentIndex() for b in self.fields)


class RatingsDialog(QDialog):
    def __init__(self, photos, visible, selected, prefs, parent=None):
        super().__init__(parent)
        self.setWindowTitle("AI 自动评星")
        self.setMinimumWidth(548)
        self.ratings = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(13)
        layout.addWidget(label("按 AI 结果评星", "Title"))
        layout.addWidget(label("只填入未评分的照片，已有星级保持不变。使用本机结果，无需重新分析。"))
        self.scope = ComboBox()
        self.scope.setAccessibleName("评星范围")
        self.scopes = []
        chosen = [p for p in visible if p.id in selected]
        if chosen:
            self.scope.addItem(f"仅当前选中   ·   {len(chosen)} 张")
            self.scopes.append(chosen)
        if len(visible) != len(photos):
            self.scope.addItem(f"当前列表   ·   {len(visible)} 张（遵循搜索和筛选）")
            self.scopes.append(visible)
        self.scope.addItem(f"整个文件夹   ·   {len(photos)} 张（忽略搜索和筛选）")
        self.scopes.append(photos)
        if len(chosen) == 1 and len(photos) > 1:
            self.scope.setCurrentIndex(1)
        layout.addWidget(self.scope)
        self.best = CheckBox("仅给同组首选和备选评星，跳过单张和未排出名次的照片")
        if any(p.pick and "original_rank" in p.pick for p in photos):
            self.best.setText("仅给当前首选和备选评星（含个人偏好调整）")
        layout.addWidget(self.best)
        self.rules = GradeMap(prefs.mapping, prefs.notes)
        layout.addWidget(self.rules)
        self.summary = label("", "Hint")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.details = QListWidget()
        self.details.setObjectName("Batches")
        self.details.setFixedHeight(130)
        self.details.setAccessibleName("将要评星的照片")
        self.details.hide()
        layout.addWidget(self.details)
        note = label("应用时记住本次规则。新星级会影响按星级导出的范围。\n"
                     "只在本机评星，不修改原片或已有副本。按 Ctrl+Z 可整批撤销评星。")
        layout.addWidget(note)
        actions = QHBoxLayout()
        self.preview = button("查看清单", self.toggle_details)
        actions.addWidget(self.preview)
        actions.addStretch()
        self.cancel = button("取消", self.reject, "Open")
        self.cancel.setDefault(True)
        actions.addWidget(self.cancel)
        self.apply = button("应用评星", self.accept, "Primary")
        actions.addWidget(self.apply)
        layout.addLayout(actions)
        self.scope.currentIndexChanged.connect(self.refresh)
        self.best.toggled.connect(self.refresh)
        self.rules.changed.connect(self.refresh)
        self.refresh()

    def toggle_details(self):
        self.details.setVisible(self.details.isHidden())
        self.preview.setText("查看清单" if self.details.isHidden() else "收起清单")
        self.refresh()
        self.adjustSize()

    def refresh(self, *_):
        rule = dict(zip(GRADES, self.rules.mapping))
        counts = dict.fromkeys(GRADES, 0)
        self.ratings = {}
        self.details.clear()
        rated = missing = other = 0
        for photo in self.scopes[self.scope.currentIndex()]:
            pick = photo.pick
            if photo.rating:
                rated += 1
            elif not pick or pick.get("grade") not in rule or photo.scan_status in ("MISSING", "REPLACED"):
                missing += 1
            elif self.best.isChecked() and (pick.get("mixed") or pick.get("rank") not in (1, 2)):
                other += 1
            else:
                grade = pick["grade"]
                counts[grade] += 1
                if stars := rule[grade]:
                    self.ratings[photo.id] = stars
                    if not self.details.isHidden():
                        self.details.addItem(f"{stars} ★    ·    {grade}    ·    {photo.relative_path}")
        for heading, grade in zip(self.rules.labels, GRADES):
            heading.setText(f"{grade}   ·   {counts[grade]} 张")
        n = len(self.ratings)
        skipped = sum(counts.values()) - n + other
        self.summary.setText(f"将评星 {n} 张    ·    保留已有星级 {rated} 张\n"
                             f"无可用结果 {missing} 张    ·    按规则跳过 {skipped} 张")
        self.preview.setEnabled(bool(n) or not self.details.isHidden())
        self.apply.setText(f"应用到 {n} 张" if n else "暂无可评星照片")
        self.apply.setEnabled(n > 0)
