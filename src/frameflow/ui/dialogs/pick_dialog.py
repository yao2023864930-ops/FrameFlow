"""Explicit consent is per run and never remembered."""
from collections import Counter

from PySide6.QtWidgets import QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QVBoxLayout
from frameflow.ai.qwen import DETAIL, FLASH, PRICES, fee
from frameflow.ai.qwen_key import load_key
from frameflow.ai.picks import Options
from frameflow.ui.dialogs.qwen_key_dialog import QwenKeyDialog
from frameflow.ui.preferences import GRADES, Preferences
from frameflow.ui.studio import CheckBox, ComboBox, button, label


class ClearPicksDialog(QDialog):
    """Confirm exactly which local results will be removed, independently of stars."""
    def __init__(self, project, photos, visible, selected, parent=None, *, large=False):
        super().__init__(parent)
        self.setWindowTitle("清除 AI 结果")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)
        layout.addWidget(label("清除 AI 选片结果", "Title"))
        folder = label(f"{project.name}   ·   共 {len(photos)} 张照片")
        folder.setToolTip(project.source_path)
        folder.setWordWrap(True)
        layout.addWidget(folder)
        self.scope = ComboBox()
        self.scope.setAccessibleName("清除范围")
        self.scopes = []

        def add_scope(title, rows):
            picks = {p.id: p.pick["grade"] for p in rows if p.pick and p.project_id == project.id}
            self.scopes.append(picks)
            self.scope.addItem(f"{title}   ·   {len(picks)} 张有结果")

        chosen = [p for p in visible if p.id in selected]
        if chosen:
            add_scope("仅当前选中", chosen)
        if len(visible) != len(photos):
            add_scope("当前列表（按搜索和筛选）", visible)
        add_scope("整个文件夹（忽略搜索和筛选）", photos)
        if len(chosen) == 1 and not large and len(photos) > 1:
            # The grid highlights one photo automatically, even without a user selection.
            self.scope.setCurrentIndex(1)
        layout.addWidget(self.scope)
        self.summary = label("", "Hint")
        layout.addWidget(self.summary)
        detail = label("清除本机的等级、理由、组内推荐及历史缓存。\n"
                       "相关对比将退出偏好学习。\n"
                       "原片、已有星级、导出副本和用量记录均保留。", "")
        detail.setWordWrap(True)
        layout.addWidget(detail)
        warning = label("清除后无法撤销。重新分析需再次确认上传，可能产生费用。")
        warning.setWordWrap(True)
        layout.addWidget(warning)
        actions = QHBoxLayout()
        actions.addStretch()
        self.cancel = button("取消", self.reject, "Open")
        self.cancel.setDefault(True)
        actions.addWidget(self.cancel)
        self.confirm = button("", self.accept, "ConfirmClear")
        actions.addWidget(self.confirm)
        layout.addLayout(actions)
        self.scope.currentIndexChanged.connect(self.refresh)
        self.refresh()

    @property
    def photo_ids(self):
        return set(self.scopes[self.scope.currentIndex()])

    def refresh(self, *_):
        scope = self.scopes[self.scope.currentIndex()]
        counts = Counter(scope.values())
        self.summary.setText("       ".join(f"{grade}  {counts[grade]} 张" for grade in GRADES))
        self.confirm.setEnabled(bool(scope))
        self.confirm.setText(f"清除 {len(scope)} 张的结果" if scope else "没有可清除的结果")


def model_field(current):
    field = ComboBox()
    for model in PRICES:
        field.addItem(model.replace("qwen", "千问 ").replace("-flash", " Flash")
                      + ("   ·   经济" if model == FLASH else ""), model)
    field.setCurrentIndex(max(0, field.findData(current)))
    return field


def budget_field(current):
    field = QDoubleSpinBox()
    field.setRange(.01, 100.0)
    field.setSingleStep(.10)
    field.setPrefix("¥ ")
    field.setValue(current)
    field.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
    field.setToolTip("直接输入金额，或按上下方向键每次调整 0.10 元")
    return field


class PickDialog(QDialog):
    def __init__(self, photos, selected, parent=None):
        super().__init__(parent)
        self.setWindowTitle("千问 · 智能选片")
        self.setMinimumWidth(505)
        prefs = Preferences.read(getattr(parent, "settings", None))
        self.scored = prefs.learning
        self.scopes = []
        self.has_key = bool(load_key())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 21, 24, 22)
        layout.setSpacing(15)
        layout.addWidget(label("AI 选片", "Title"))
        layout.addWidget(label("比较人物、构图、曝光和清晰度。同组优先推荐 1–2 张。"))
        form = QFormLayout()
        form.setSpacing(12)
        self.scope = ComboBox()
        if selected:
            self.scope.addItem(f"仅当前选中  ·  {len(selected)} 张")
            self.scopes.append(selected)
        if len(photos) > 30:
            self.scope.addItem("按拍摄时间试选前 30 张")
            self.scopes.append(photos[:30])
        self.scope.addItem(f"整个文件夹  ·  {len(photos)} 张（忽略筛选）")
        self.scopes.append(photos)
        if len(selected) == 1 and len(photos) > 1:
            self.scope.setCurrentIndex(1)
        form.addRow("分析范围", self.scope)
        self.model = model_field(prefs.model)
        form.addRow("主模型", self.model)
        self.budget = budget_field(prefs.budget)
        form.addRow("本次预算", self.budget)
        layout.addLayout(form)
        self.detail = CheckBox("难选时用千问 3.8 Flash 复查（最长边 1536 px）")
        self.detail.setChecked(prefs.refine)
        layout.addWidget(self.detail)
        note = label("偏好学习已开启。本次会多返回七项分数，旧版结果需要重新分析时会计费。"
                     "手动评分和偏好仅存本机。" if self.scored else
                     "偏好学习已暂停。本次使用原始推荐，手动评分不参与学习。")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.estimate = label("", "Hint")
        self.estimate.setWordWrap(True)
        layout.addWidget(self.estimate)
        keybar = QHBoxLayout()
        self.key_state = label("")
        keybar.addWidget(self.key_state)
        keybar.addStretch()
        keybar.addWidget(button("设置密钥", self.configure, "Open"))
        layout.addLayout(keybar)
        privacy = label("仅向阿里云百炼（北京）发送所选范围的 JPEG 预览、序号和画质指标。"
                        "默认最长边 768 px，不传 RAW、文件名、路径、EXIF 或人工评分。"
                        "照片中的人脸和文字仍可见。建议不会自动改星或删片。")
        privacy.setWordWrap(True)
        layout.addWidget(privacy)
        self.consent = CheckBox("我有权上传这些照片，同意本次发送预览并按用量计费")
        layout.addWidget(self.consent)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button("取消", self.reject, "Open"))
        self.start = button("开始选片", self.accept, "Primary")
        actions.addWidget(self.start)
        layout.addLayout(actions)
        for signal in (self.scope.currentIndexChanged, self.model.currentIndexChanged,
                       self.detail.toggled, self.budget.valueChanged):
            signal.connect(self.changed)
        self.consent.toggled.connect(self.update_info)
        self.update_info()

    @property
    def photos(self):
        return self.scopes[self.scope.currentIndex()]

    @property
    def options(self):
        return Options(self.model.currentData(), self.budget.value(), self.detail.isChecked(), self.scored)

    def configure(self):
        if QwenKeyDialog(self).exec():
            self.has_key = bool(load_key())
            self.changed()

    def changed(self, *_):
        self.consent.setChecked(False)
        self.update_info()

    def update_info(self, *_):
        n = len(self.photos)
        opts = self.options
        output = 85 if opts.scored else 55
        estimate = fee(opts.model, n * (720 if opts.scored else 650), n * output)
        if opts.refine:
            review = min(n, max(2, n // 5))
            estimate += fee(DETAIL, review * (1970 if opts.scored else 1900), review * output)
        self.estimate.setText(f"{n} 张   ·   预计约 ¥{estimate:.4f}   ·   预算 ¥{opts.budget:.2f}\n"
                              "按参考单价估算，每次请求前预留费用。用量和价格以百炼账单为准。")
        self.key_state.setText("千问密钥已配置" if self.has_key else "请先配置百炼北京地域的密钥")
        self.start.setEnabled(self.has_key and self.consent.isChecked() and n > 0)
