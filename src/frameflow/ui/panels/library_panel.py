from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from frameflow.core.models import ProjectRecord
from frameflow.core.storage.device import DeviceInfo
from frameflow.paths import format_bytes
from frameflow.ui.theme.tokens import ThemeTokens
from frameflow.ui.widgets.rounded_panel import RoundedPanel


class LibraryPanel(RoundedPanel):
    open_folder_requested = Signal()
    rescan_requested = Signal()
    refresh_devices_requested = Signal()
    device_open_requested = Signal(str)
    export_requested = Signal()

    def __init__(self, tokens: ThemeTokens, parent=None):
        super().__init__("Panel", parent)
        self.tokens = tokens
        self.setMinimumWidth(238)
        self.setMaximumWidth(320)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        brand = QLabel("FrameFlow")
        brand.setObjectName("Brand")
        layout.addWidget(brand)
        subtitle = QLabel("智能摄影选片工作站")
        subtitle.setObjectName("Muted")
        layout.addWidget(subtitle)
        layout.addSpacing(8)

        layout.addWidget(self._section("当前项目"))
        self.project_name = QLabel("尚未打开项目")
        self.project_name.setObjectName("H2")
        self.project_name.setWordWrap(True)
        layout.addWidget(self.project_name)
        self.project_path = QLabel("选择一个照片文件夹开始")
        self.project_path.setObjectName("Muted")
        self.project_path.setWordWrap(True)
        layout.addWidget(self.project_path)
        self.project_counts = QLabel("0 张照片")
        self.project_counts.setObjectName("Dim")
        layout.addWidget(self.project_counts)

        layout.addWidget(self._divider())
        devices_header = QHBoxLayout()
        devices_header.setContentsMargins(0, 0, 0, 0)
        devices_header.addWidget(self._section("已连接设备"))
        devices_header.addStretch(1)
        refresh = QPushButton("刷新")
        refresh.setObjectName("Ghost")
        refresh.setFixedHeight(24)
        refresh.clicked.connect(self.refresh_devices_requested)
        devices_header.addWidget(refresh)
        layout.addLayout(devices_header)
        self.devices_container = QWidget()
        self.devices_layout = QVBoxLayout(self.devices_container)
        self.devices_layout.setContentsMargins(0, 0, 0, 0)
        self.devices_layout.setSpacing(6)
        layout.addWidget(self.devices_container)
        hint = QLabel("只检测，不自动扫描；请手动选择目录")
        hint.setObjectName("Dim")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        layout.addWidget(self._divider())
        layout.addWidget(self._section("扫描状态"))
        self.scan_state = QLabel("就绪")
        self.scan_state.setObjectName("Muted")
        self.scan_state.setWordWrap(True)
        layout.addWidget(self.scan_state)
        self.cache_info = QLabel("")
        self.cache_info.setObjectName("Dim")
        self.cache_info.setWordWrap(True)
        layout.addWidget(self.cache_info)
        layout.addStretch(1)

        self.open_button = QPushButton("打开照片文件夹")
        self.open_button.setObjectName("Primary")
        self.open_button.clicked.connect(self.open_folder_requested)
        layout.addWidget(self.open_button)
        self.rescan_button = QPushButton("重新扫描")
        self.rescan_button.setObjectName("Ghost")
        self.rescan_button.clicked.connect(self.rescan_requested)
        self.rescan_button.setEnabled(False)
        layout.addWidget(self.rescan_button)
        self.export_button = QPushButton("导出人工保留原片")
        self.export_button.setObjectName("Ghost")
        self.export_button.clicked.connect(self.export_requested)
        self.export_button.setEnabled(False)
        layout.addWidget(self.export_button)

    def _section(self, text: str) -> QLabel:
        label = QLabel(text.upper())
        label.setObjectName("Section")
        return label

    def _divider(self) -> QFrame:
        divider = QFrame()
        divider.setObjectName("Divider")
        divider.setFrameShape(QFrame.Shape.NoFrame)
        return divider

    def _clear_devices(self) -> None:
        while self.devices_layout.count():
            item = self.devices_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def set_devices(self, devices: list[DeviceInfo]) -> None:
        self._clear_devices()
        removable = [device for device in devices if device.removable]
        fixed = [device for device in devices if not device.removable]
        if not removable:
            empty = QLabel("未检测到可移动设备")
            empty.setObjectName("Dim")
            self.devices_layout.addWidget(empty)
            if fixed:
                hint = QLabel(f"另检测到 {len(fixed)} 个本机卷，可用“打开照片文件夹”")
                hint.setObjectName("Dim")
                hint.setWordWrap(True)
                self.devices_layout.addWidget(hint)
            return
        for device in removable:
            button = QPushButton(
                f"{device.name}\n{device.mount_path}  ·  {device.kind_label}  ·  {format_bytes(device.free_bytes)} 可用"
            )
            button.setObjectName("DeviceRow")
            button.setToolTip(device.mount_path)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet("text-align: left; padding: 8px 10px;")
            button.setFixedHeight(54)
            button.clicked.connect(lambda _checked=False, path=device.mount_path: self.device_open_requested.emit(path))
            self.devices_layout.addWidget(button)
        if fixed:
            hint = QLabel(f"另检测到 {len(fixed)} 个本机卷")
            hint.setObjectName("Dim")
            self.devices_layout.addWidget(hint)

    def set_project(self, project: ProjectRecord | None) -> None:
        if project is None:
            self.project_name.setText("尚未打开项目")
            self.project_path.setText("选择一个照片文件夹开始")
            self.project_counts.setText("0 张照片")
            self.rescan_button.setEnabled(False)
            self.export_button.setEnabled(False)
            return
        self.project_name.setText(project.name)
        self.project_path.setText(project.source_path)
        self.project_path.setToolTip(project.source_path)
        state_labels = {
            "IDLE": "未扫描",
            "SCANNING": "扫描中",
            "DONE": "完成",
            "FAILED": "失败",
            "CANCELLED": "已取消",
        }
        self.project_counts.setText(
            f"{project.photo_count} 张照片  ·  扫描{state_labels.get(project.scan_status, project.scan_status)}"
        )
        self.rescan_button.setEnabled(True)
        self.export_button.setEnabled(True)

    def set_scan_state(self, text: str) -> None:
        self.scan_state.setText(text)

    def set_cache_info(self, text: str) -> None:
        self.cache_info.setText(text)

    def set_busy(self, busy: bool) -> None:
        self.open_button.setEnabled(not busy)
        self.rescan_button.setEnabled(not busy and self.project_name.text() != "尚未打开项目")
        self.rescan_button.setText("扫描中…" if busy else "重新扫描")
        self.export_button.setEnabled(not busy and self.project_name.text() != "尚未打开项目")
