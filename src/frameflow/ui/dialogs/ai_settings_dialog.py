from __future__ import annotations

import keyring
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from frameflow.ai.service import AISettings, KEYRING_SERVICE, KEYRING_USERNAME, load_api_key


class AISettingsDialog(QDialog):
    def __init__(self, settings: AISettings, parent: QWidget | None = None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("FrameFlow · AI 设置")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        title = QLabel("DeepSeek 视觉 API")
        title.setObjectName("Title")
        layout.addWidget(title)
        hint = QLabel(
            "Base URL 默认 https://api.deepseek.com，模型 deepseek-flash。"
            "API Key 只写入 Windows Credential Manager，不写入项目、数据库或日志。"
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QFormLayout()
        form.setSpacing(8)
        self.base_url = QLineEdit(settings.base_url)
        self.model = QLineEdit(settings.model)
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText(
            "已保存（留空保持不变）" if load_api_key() else "sk-..."
        )
        form.addRow("Base URL", self.base_url)
        form.addRow("模型", self.model)
        form.addRow("API Key", self.api_key)
        layout.addLayout(form)

        status = QLabel("当前 Key：已配置" if load_api_key() else "当前 Key：未配置")
        status.setObjectName("Info" if load_api_key() else "Danger")
        layout.addWidget(status)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _save(self) -> None:
        base_url = self.base_url.text().strip().rstrip("/")
        model = self.model.text().strip()
        if not base_url.startswith(("https://", "http://")) or not model:
            return
        key = self.api_key.text().strip()
        if key:
            keyring.set_password(KEYRING_SERVICE, KEYRING_USERNAME, key)
        self.settings.base_url = base_url
        self.settings.model = model
        self.accept()


class AIConsentDialog(QDialog):
    def __init__(self, count: int, settings: AISettings, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("FrameFlow · 云端 AI 分析确认")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        title = QLabel(f"将分析 {count} 张照片")
        title.setObjectName("Title")
        layout.addWidget(title)
        detail = QLabel(
            f"服务商：{settings.provider}\n"
            f"模型：{settings.model}\n"
            f"Base URL：{settings.base_url}\n\n"
            "将上传：512 px 低分辨率 JPEG 预览（重新编码，已去除 EXIF/GPS）和内部照片 ID。\n"
            "不会上传：RAW 原片、完整 EXIF、GPS、文件名、完整路径。\n\n"
            "AI 只给出风险/场景/建议，不会修改人工保留或排除状态。"
        )
        detail.setObjectName("Muted")
        detail.setWordWrap(True)
        layout.addWidget(detail)
        warning = QLabel("继续即表示你确认将这些低分辨率预览发送到上述服务商。")
        warning.setObjectName("Accent")
        warning.setWordWrap(True)
        layout.addWidget(warning)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("开始分析")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
