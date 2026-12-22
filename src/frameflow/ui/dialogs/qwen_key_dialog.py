from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QVBoxLayout

from frameflow.ai.qwen_key import save_key
from frameflow.ui.studio import button, label


class QwenKeyDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("FrameFlow · 千问密钥")
        self.setMinimumWidth(465)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)
        layout.addWidget(label("连接千问视觉模型", "Title"))
        layout.addWidget(label("请粘贴阿里云百炼（北京）的 API Key。\n仅保存到 Windows 凭据管理器，不写入项目或照片。"))
        self.field = QLineEdit()
        self.field.setEchoMode(QLineEdit.EchoMode.Password)
        self.field.setPlaceholderText("API Key")
        self.field.setMaxLength(1024)
        layout.addWidget(self.field)
        self.hint = label("仅保存密钥，不会自动上传照片。")
        layout.addWidget(self.hint)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button("取消", self.reject, "Open"))
        save = button("安全保存", self.store, "Primary")
        save.setDefault(True)
        row.addWidget(save)
        layout.addLayout(row)

    def store(self):
        try:
            save_key(self.field.text())
        except ValueError:
            self.hint.setText("格式不正确，请粘贴完整的百炼 API Key。")
        except Exception:
            self.hint.setText("无法写入系统凭据管理器，请检查 Windows 设置。")
        else:
            self.field.clear()
            self.accept()
