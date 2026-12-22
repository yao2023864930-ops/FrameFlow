from __future__ import annotations

from PySide6.QtCore import QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from frameflow.core.analysis.hashing import sharpness_label
from frameflow.core.models import PhotoRecord
from frameflow.paths import format_bytes
from frameflow.ui.theme.tokens import ThemeTokens
from frameflow.ui.widgets.rounded_panel import RoundedPanel


class PreviewWidget(QWidget):
    def __init__(self, tokens: ThemeTokens, parent=None):
        super().__init__(parent)
        self.tokens = tokens
        self._pixmap: QPixmap | None = None
        self.setFixedHeight(140)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_pixmap(self, pixmap: QPixmap | None) -> None:
        self._pixmap = pixmap
        self.update()

    @property
    def has_pixmap(self) -> bool:
        return self._pixmap is not None and not self._pixmap.isNull()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(outer, self.tokens.radius_lg, self.tokens.radius_lg)
        painter.fillPath(path, QColor(self.tokens.surface_elevated))
        if self._pixmap is not None and not self._pixmap.isNull():
            painter.save()
            painter.setClipPath(path)
            target = QRectF(self.rect()).adjusted(1, 1, -1, -1)
            scale = max(target.width() / self._pixmap.width(), target.height() / self._pixmap.height())
            source_width = target.width() / scale
            source_height = target.height() / scale
            source = QRectF(
                (self._pixmap.width() - source_width) / 2,
                (self._pixmap.height() - source_height) / 2,
                source_width,
                source_height,
            )
            painter.drawPixmap(target, self._pixmap, source)
            painter.restore()
        else:
            painter.setPen(QColor(self.tokens.text_dim))
            font = painter.font()
            font.setPixelSize(11)
            painter.setFont(font)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "选择一张照片查看预览")
        painter.setPen(QColor(self.tokens.border))
        painter.drawPath(path)


class MetadataPanel(RoundedPanel):
    status_requested = Signal(str)
    rating_requested = Signal(int)
    favorite_requested = Signal(bool)
    color_requested = Signal(object)
    analyze_requested = Signal()
    groups_requested = Signal()
    ai_analyze_requested = Signal()
    ai_settings_requested = Signal()

    def __init__(self, tokens: ThemeTokens, parent=None):
        super().__init__("Panel", parent)
        self.tokens = tokens
        self.setMinimumWidth(280)
        self.setMaximumWidth(380)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.scroll = scroll
        content = QWidget()
        content.setObjectName("MetadataContent")
        content.setStyleSheet("QWidget#MetadataContent { background: transparent; }")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(8)

        title = QLabel("照片信息")
        title.setObjectName("Title")
        layout.addWidget(title)
        self.preview = PreviewWidget(tokens)
        layout.addWidget(self.preview)

        self.file_name = QLabel("未选择照片")
        self.file_name.setObjectName("H2")
        self.file_name.setWordWrap(True)
        layout.addWidget(self.file_name)
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        layout.addWidget(self.summary)
        self.error_label = QLabel("")
        self.error_label.setObjectName("Danger")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.rows = QGridLayout()
        self.rows.setHorizontalSpacing(12)
        self.rows.setVerticalSpacing(6)
        self.rows.setColumnStretch(1, 1)
        self._values: dict[str, QLabel] = {}
        fields = [
            ("拍摄时间", "capture_time"),
            ("相机", "camera"),
            ("镜头", "lens"),
            ("焦距", "focal"),
            ("光圈", "aperture"),
            ("快门", "shutter"),
            ("ISO", "iso"),
            ("曝光补偿", "exposure"),
            ("尺寸", "dimensions"),
            ("文件大小", "size"),
            ("GPS", "gps"),
        ]
        for row, (label_text, key) in enumerate(fields):
            label = QLabel(label_text)
            label.setObjectName("Muted")
            value = QLabel("—")
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            value.setWordWrap(True)
            self.rows.addWidget(label, row, 0)
            self.rows.addWidget(value, row, 1)
            self._values[key] = value
        layout.addLayout(self.rows)

        selection = QFrame()
        selection.setObjectName("Chip")
        selection_layout = QVBoxLayout(selection)
        selection_layout.setContentsMargins(12, 10, 12, 10)
        selection_layout.setSpacing(8)
        heading = QLabel("人工选择")
        heading.setObjectName("Section")
        selection_layout.addWidget(heading)

        status_row = QHBoxLayout()
        status_row.setSpacing(5)
        self.status_group = QButtonGroup(self)
        self.status_group.setExclusive(True)
        self.status_buttons: dict[str, QPushButton] = {}
        for label, value in (("保留", "SELECTED"), ("排除", "REJECTED"), ("未决定", "UNDECIDED")):
            button = QPushButton(label)
            button.setObjectName("Choice")
            button.setCheckable(True)
            button.setFixedHeight(25)
            self.status_group.addButton(button)
            self.status_buttons[value] = button
            status_row.addWidget(button)
            button.clicked.connect(lambda _checked=False, status=value: self.status_requested.emit(status))
        status_row.addStretch(1)
        selection_layout.addLayout(status_row)

        rating_row = QHBoxLayout()
        rating_row.setSpacing(2)
        rating_label = QLabel("评分")
        rating_label.setObjectName("Muted")
        rating_row.addWidget(rating_label)
        self.rating_buttons: list[QPushButton] = []
        for rating in range(1, 6):
            button = QPushButton("☆")
            button.setObjectName("Star")
            button.setFixedSize(24, 24)
            button.clicked.connect(lambda _checked=False, value=rating: self.rating_requested.emit(value))
            self.rating_buttons.append(button)
            rating_row.addWidget(button)
        self.favorite_button = QPushButton("收藏")
        self.favorite_button.setObjectName("Choice")
        self.favorite_button.setCheckable(True)
        self.favorite_button.setFixedHeight(25)
        self.favorite_button.toggled.connect(lambda checked: self.favorite_requested.emit(checked))
        rating_row.addWidget(self.favorite_button)
        rating_row.addStretch(1)
        selection_layout.addLayout(rating_row)

        color_row = QHBoxLayout()
        color_row.setSpacing(5)
        color_label = QLabel("颜色")
        color_label.setObjectName("Muted")
        color_row.addWidget(color_label)
        self.color_group = QButtonGroup(self)
        self.color_group.setExclusive(True)
        self.color_buttons: dict[str, QPushButton] = {}
        color_values = {
            "RED": "#D96C6C",
            "YELLOW": "#D9A441",
            "GREEN": "#6FBF8F",
            "BLUE": "#6FA8DC",
            "PURPLE": "#A78BFA",
        }
        for value, color in color_values.items():
            button = QPushButton()
            button.setObjectName("ColorDot")
            button.setCheckable(True)
            button.setFixedSize(18, 18)
            button.setStyleSheet(
                f"QPushButton#ColorDot {{ background: {color}; border: 2px solid transparent; border-radius: 9px; }}"
                f"QPushButton#ColorDot:checked {{ border-color: #F4F5F7; }}"
            )
            self.color_group.addButton(button)
            self.color_buttons[value] = button
            color_row.addWidget(button)
            button.clicked.connect(lambda _checked=False, label=value: self.color_requested.emit(label))
        clear_color = QPushButton("清除")
        clear_color.setObjectName("Ghost")
        clear_color.setFixedHeight(24)
        clear_color.clicked.connect(lambda: self.color_requested.emit(None))
        color_row.addWidget(clear_color)
        color_row.addStretch(1)
        selection_layout.addLayout(color_row)
        layout.addWidget(selection)

        divider = QFrame()
        divider.setObjectName("Divider")
        layout.addWidget(divider)
        section = QLabel("本地分析")
        section.setObjectName("Section")
        layout.addWidget(section)
        self.sharpness_value = QLabel("未分析")
        self.sharpness_value.setObjectName("Muted")
        self.sharpness_value.setWordWrap(True)
        layout.addWidget(self.sharpness_value)
        self.group_value = QLabel("未分组")
        self.group_value.setObjectName("Muted")
        self.group_value.setWordWrap(True)
        layout.addWidget(self.group_value)
        local_actions = QHBoxLayout()
        local_actions.setSpacing(6)
        self.analyze_button = QPushButton("本地分析")
        self.analyze_button.setObjectName("Ghost")
        self.analyze_button.setFixedHeight(25)
        self.analyze_button.setToolTip("计算清晰度、pHash/dHash，并重建重复/连拍/相似分组")
        self.groups_button = QPushButton("查看分组")
        self.groups_button.setObjectName("Ghost")
        self.groups_button.setFixedHeight(25)
        self.groups_button.setToolTip("查看、合并、拆分分组或移出成员")
        local_actions.addWidget(self.analyze_button)
        local_actions.addWidget(self.groups_button)
        local_actions.addStretch(1)
        layout.addLayout(local_actions)
        self.analyze_button.clicked.connect(lambda: self.analyze_requested.emit())
        self.groups_button.clicked.connect(lambda: self.groups_requested.emit())

        ai = QFrame()
        ai.setObjectName("Chip")
        ai_layout = QVBoxLayout(ai)
        ai_layout.setContentsMargins(12, 10, 12, 10)
        ai_layout.setSpacing(4)
        self.ai_title = QLabel("AI 建议 · 未分析")
        self.ai_title.setObjectName("Info")
        ai_layout.addWidget(self.ai_title)
        self.ai_risk = QLabel("风险：—")
        self.ai_risk.setObjectName("Muted")
        self.ai_risk.setWordWrap(True)
        ai_layout.addWidget(self.ai_risk)
        self.ai_scene = QLabel("场景：—")
        self.ai_scene.setObjectName("Muted")
        self.ai_scene.setWordWrap(True)
        ai_layout.addWidget(self.ai_scene)
        self.ai_recommendation = QLabel("建议：—")
        self.ai_recommendation.setObjectName("Muted")
        self.ai_recommendation.setWordWrap(True)
        ai_layout.addWidget(self.ai_recommendation)
        self.ai_reasoning = QLabel("")
        self.ai_reasoning.setObjectName("Dim")
        self.ai_reasoning.setWordWrap(True)
        ai_layout.addWidget(self.ai_reasoning)
        ai_note = QLabel("AI 只给建议，不改变人工保留/排除。")
        ai_note.setObjectName("Dim")
        ai_note.setWordWrap(True)
        ai_layout.addWidget(ai_note)
        ai_actions = QHBoxLayout()
        ai_actions.setSpacing(6)
        self.ai_analyze_button = QPushButton("AI 分析")
        self.ai_analyze_button.setObjectName("Ghost")
        self.ai_analyze_button.setFixedHeight(25)
        self.ai_settings_button = QPushButton("AI 设置")
        self.ai_settings_button.setObjectName("Ghost")
        self.ai_settings_button.setFixedHeight(25)
        ai_actions.addWidget(self.ai_analyze_button)
        ai_actions.addWidget(self.ai_settings_button)
        ai_actions.addStretch(1)
        ai_layout.addLayout(ai_actions)
        self.ai_analyze_button.clicked.connect(lambda: self.ai_analyze_requested.emit())
        self.ai_settings_button.clicked.connect(lambda: self.ai_settings_requested.emit())
        layout.addWidget(ai)
        layout.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self.clear()
        self.set_analysis_enabled(False)
        self.set_ai_enabled(False)

    def _set_selection_enabled(self, enabled: bool) -> None:
        for button in self.status_buttons.values():
            button.setEnabled(enabled)
        for button in self.rating_buttons:
            button.setEnabled(enabled)
        self.favorite_button.setEnabled(enabled)
        for button in self.color_buttons.values():
            button.setEnabled(enabled)

    def _update_selection_controls(self, photo: PhotoRecord | None) -> None:
        if photo is None:
            self._set_selection_enabled(False)
            return
        self._set_selection_enabled(True)
        blockers = [QSignalBlocker(button) for button in self.status_buttons.values()]
        blockers += [QSignalBlocker(button) for button in self.color_buttons.values()]
        blockers.append(QSignalBlocker(self.favorite_button))
        for status, button in self.status_buttons.items():
            button.setChecked(photo.selection_status == status)
        for index, button in enumerate(self.rating_buttons, start=1):
            button.setText("★" if index <= photo.rating else "☆")
            button.setStyleSheet(
                "color: #D9A441; border: none; background: transparent;"
                if index <= photo.rating
                else "color: #6E7680; border: none; background: transparent;"
            )
        self.favorite_button.setChecked(photo.is_favorite)
        for color, button in self.color_buttons.items():
            button.setChecked(photo.color_label == color)
        del blockers

    def _set(self, key: str, value: str) -> None:
        self._values[key].setText(value or "—")

    def _update_local_analysis(self, photo: PhotoRecord | None) -> None:
        if photo is None:
            self.sharpness_value.setText("未分析")
            self.group_value.setText("未分组")
            return
        label, role = sharpness_label(photo.sharpness)
        self.sharpness_value.setText(f"清晰度：{label}（Laplacian）")
        colors = {
            "danger": self.tokens.danger,
            "info": self.tokens.info,
            "success": self.tokens.success,
            "muted": self.tokens.text_muted,
        }
        self.sharpness_value.setStyleSheet(f"color: {colors.get(role, self.tokens.text_muted)};")
        group_labels = {
            "DUPLICATE": "重复",
            "BURST": "连拍",
            "SIMILAR": "相似",
            "MIXED": "合并",
        }
        if photo.group_type and photo.group_size > 1:
            self.group_value.setText(
                f"分组：{group_labels.get(photo.group_type, photo.group_type)} · {photo.group_size} 张"
            )
        else:
            self.group_value.setText("分组：未分组")

    def set_analysis_enabled(self, enabled: bool) -> None:
        self.analyze_button.setEnabled(enabled)
        self.groups_button.setEnabled(enabled)

    def _update_ai(self, photo: PhotoRecord | None) -> None:
        if photo is None:
            self.ai_title.setText("AI 建议 · 未分析")
            self.ai_risk.setText("风险：—")
            self.ai_scene.setText("场景：—")
            self.ai_recommendation.setText("建议：—")
            self.ai_reasoning.setText("")
            return
        if photo.ai_status == "ANALYZED":
            self.ai_title.setText("AI 建议 · 仅供参考")
            risk = photo.ai_risk_level or "—"
            risk_types = "、".join(photo.ai_risk_types or [])
            self.ai_risk.setText(f"风险：{risk}" + (f"（{risk_types}）" if risk_types else ""))
            scene_labels = {
                "stage": "舞台",
                "group_portrait": "人物合影",
                "sports": "运动抓拍",
                "indoor_event": "室内活动",
                "outdoor_event": "室外活动",
                "closeup": "特写",
                "landscape": "风景",
                "other": "其他",
            }
            self.ai_scene.setText(f"场景：{scene_labels.get(photo.ai_scene or '', photo.ai_scene or '—')}")
            recommendation_labels = {"KEEP": "建议保留", "REVIEW": "建议复查", "REJECT": "建议排除"}
            confidence = f"{photo.ai_confidence:.0%}" if photo.ai_confidence is not None else "—"
            self.ai_recommendation.setText(
                f"建议：{recommendation_labels.get(photo.ai_recommendation or '', '—')} · 置信度 {confidence}"
            )
            self.ai_reasoning.setText(photo.ai_reasoning or "")
            colors = {
                "HIGH": self.tokens.danger,
                "MEDIUM": self.tokens.accent,
                "LOW": self.tokens.info,
                "NONE": self.tokens.success,
            }
            self.ai_risk.setStyleSheet(f"color: {colors.get(risk, self.tokens.text_muted)};")
        elif photo.ai_status == "FAILED":
            self.ai_title.setText("AI 建议 · 分析失败")
            self.ai_risk.setText("风险：—")
            self.ai_scene.setText("场景：—")
            self.ai_recommendation.setText("建议：—")
            self.ai_reasoning.setText("云端 AI 失败不影响本地浏览和人工选片，可重试。")
            self.ai_risk.setStyleSheet(f"color: {self.tokens.danger};")
        else:
            self.ai_title.setText("AI 建议 · 未分析")
            self.ai_risk.setText("风险：—")
            self.ai_scene.setText("场景：—")
            self.ai_recommendation.setText("建议：—")
            self.ai_reasoning.setText("")
            self.ai_risk.setStyleSheet("")

    def set_ai_enabled(self, enabled: bool) -> None:
        self.ai_analyze_button.setEnabled(enabled)

    def clear(self) -> None:
        self.file_name.setText("未选择照片")
        self.summary.setText("")
        self.preview.set_pixmap(None)
        self.error_label.hide()
        for value in self._values.values():
            value.setText("—")
        self._update_selection_controls(None)
        self._update_local_analysis(None)
        self._update_ai(None)

    def set_photo(self, photo: PhotoRecord, pixmap: QPixmap | None = None) -> None:
        self.file_name.setText(photo.file_name)
        self.file_name.setToolTip(photo.file_path)
        self.summary.setText(
            f"{photo.file_format}  ·  {format_bytes(photo.file_size)}  ·  {photo.dimensions}"
        )
        if photo.error_message:
            self.error_label.setText(photo.error_message)
            self.error_label.show()
        else:
            self.error_label.hide()
        self._set("capture_time", photo.capture_time or "—")
        self._set("camera", photo.camera_model or "—")
        self._set("lens", photo.lens_model or "—")
        self._set("focal", f"{photo.focal_length:.0f} mm" if photo.focal_length else "—")
        self._set("aperture", f"f/{photo.aperture:.1f}" if photo.aperture else "—")
        self._set("shutter", photo.shutter_speed or "—")
        self._set("iso", str(photo.iso) if photo.iso else "—")
        self._set(
            "exposure",
            f"{photo.exposure_compensation:+.1f} EV" if photo.exposure_compensation is not None else "—",
        )
        self._set("dimensions", photo.dimensions)
        self._set("size", format_bytes(photo.file_size))
        if photo.gps_lat is not None and photo.gps_lon is not None:
            self._set("gps", f"{photo.gps_lat:.5f}, {photo.gps_lon:.5f}（仅本地）")
        else:
            self._set("gps", "—")
        self.preview.set_pixmap(pixmap)
        self._update_selection_controls(photo)
        self._update_local_analysis(photo)
        self._update_ai(photo)

    def set_preview(self, pixmap: QPixmap | None) -> None:
        self.preview.set_pixmap(pixmap)
