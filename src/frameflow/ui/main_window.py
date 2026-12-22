from pathlib import Path
from collections import Counter
from dataclasses import replace

from PySide6.QtCore import Qt, QThreadPool, QTimer
from PySide6.QtGui import QGuiApplication, QShortcut
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QScrollArea,
    QSizePolicy, QSlider, QStackedWidget, QVBoxLayout, QWidget,
)
from frameflow.config import RAW_EXTENSIONS
from frameflow import __version__
from frameflow.ai.learning import personalize
from frameflow.ai.picks import apply_picks, clear_picks
from frameflow.ai.qwen import DIMENSIONS, valid_scores
from frameflow.ui.learning import ProfileLoader
from frameflow.ui.pick_panel import PickPanel
from frameflow.ui.dialogs.pick_dialog import ClearPicksDialog
from frameflow.ui.dialogs.qwen_key_dialog import QwenKeyDialog
from frameflow.ui.dialogs.ratings_dialog import RatingsDialog
from frameflow.ui.dialogs.settings_dialog import SettingsDialog
from frameflow.core.storage.device import volume_identity
from frameflow.core.tasks.analysis_task import AnalysisTask
from frameflow.core.tasks.runner import ScanTask
from frameflow.core.export.handoffs import Handoffs
from frameflow.ui.dialogs.handoff_dialog import HandoffDialog
from frameflow.ui.dialogs.export_dialog import ExportDialog
from frameflow.ui.dialogs.group_dialog import GroupBrowserDialog
from frameflow.ui.photo_grid.model import PhotoListModel
from frameflow.ui.photo_grid.view import PhotoGridView
from frameflow.ui.icons import app_icon, icon, logo, set_icon
from frameflow.ui.preferences import Preferences, SORTS
from frameflow.ui.studio import CheckBox, ComboBox, ElidedLabel, bar, button, label
from frameflow.ui.theme.appearance import resolve, stylesheet
from frameflow.ui.viewer import Viewer


class MainWindow(QMainWindow):
    def __init__(self, context, parent=None, *, restore=True):
        super().__init__(parent)
        self.context = context
        self.settings = context.settings
        self.prefs = Preferences.read(self.settings)
        self.profile_loader = ProfileLoader(context.database, self)
        self.profile_loader.changed.connect(self._profile_ready)
        self.tokens = resolve(self.prefs.mode, self.prefs.accent)
        self._preview = self.prefs
        self._current_project = self._scan_task = self._analysis_task = None
        self._all = []
        self._filter = -1
        self._compare_ids = set()
        self._current_photo_id = None
        self._immersive = False
        self.notes = self.prefs.notes
        self.model = PhotoListModel(context.paths, context.thumbnail_service, self)
        self.setWindowTitle(f"FrameFlow  {__version__}")
        self.setWindowIcon(app_icon())
        self.setStyleSheet(stylesheet(self.tokens))
        self.resize(1380, 860)
        self.setMinimumSize(990, 620)
        main = QWidget()
        main.setObjectName("Main")
        self.setCentralWidget(main)
        body = QHBoxLayout(main)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self._sidebar()
        body.addWidget(self.side)
        space = QVBoxLayout()
        space.setSpacing(0)
        body.addLayout(space, 1)
        self._header()
        space.addWidget(self.header)
        self.stack = QStackedWidget()
        self.view = PhotoGridView(self.model, self.tokens)
        self.view.current_photo_changed.connect(self._current)
        self.view.doubleClicked.connect(lambda _: self.toggle_view())
        self.view.toggle_requested.connect(self.toggle_view)
        self.view.rating_requested.connect(self.rate)
        self.view.undo_requested.connect(self.undo)
        self.view.zoom_requested.connect(lambda step: self.slider.setValue(self.slider.value()+step))
        self.stack.addWidget(self.view)
        self.viewer = Viewer(context.thumbnail_generator)
        self.viewer.info.connect(self.quality.setText)
        self.viewer.navigate.connect(self.step)
        self.stack.addWidget(self.viewer)
        self.empty = QWidget()
        blank = QVBoxLayout(self.empty)
        blank.addStretch()
        self.mark = QLabel()
        self.mark.setPixmap(logo(64))
        self.empty_title = label("从一组照片开始", "Hero")
        self.hint = label("选择相机卡中的文件夹，原片留在卡上。")
        self.start = button("打开照片文件夹", lambda: self.clear_filters() if self._all else self.choose(), "Primary")
        blank.setSpacing(17)
        for w in (self.mark, self.empty_title, self.hint, self.start):
            blank.addWidget(w, alignment=Qt.AlignmentFlag.AlignHCenter)
        blank.addStretch()
        self.stack.addWidget(self.empty)
        self.stack.setCurrentWidget(self.empty)
        space.addWidget(self.stack, 1)
        self._footer()
        space.addWidget(self.footer)
        self._update_notes()
        self._shortcuts()
        self.apply_appearance(self.prefs)
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._system_theme)
        self._mode(False)
        self.footer.hide()
        self.setAcceptDrops(True)
        if restore and self.prefs.restore:
            QTimer.singleShot(0, self._load_last_project)

    def _sidebar(self):
        self.side = QWidget()
        self.side.setObjectName("Side")
        rail = QVBoxLayout(self.side)
        rail.setContentsMargins(0, 0, 0, 0)
        rail.setSpacing(0)
        scroll = QScrollArea()
        scroll.setObjectName("RailScroll")
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rail.addWidget(scroll, 1)
        content = QWidget()
        content.setObjectName("RailContent")
        scroll.setWidget(content)
        self.side.setFixedWidth(222)
        col = QVBoxLayout(content)
        col.setContentsMargins(13, 13, 13, 10)
        col.setSpacing(3)
        brand = QHBoxLayout()
        brand.setSpacing(8)
        icon = QLabel()
        icon.setPixmap(logo(34))
        brand.addWidget(icon)
        brand.addWidget(label("FrameFlow", "Brand"))
        brand.addStretch()
        col.addLayout(brand)
        col.addSpacing(12)
        self.open_button = button("  打开文件夹", self.choose, "Open", "Ctrl+O")
        col.addWidget(self.open_button)
        self.devices = button("  存储卡与最近项目", self.sources, "Row")
        col.addWidget(self.devices)
        col.addSpacing(9)
        col.addWidget(label("  资料库", "Section"))
        self.filters = {}
        for i in range(-1, 6):
            if i == 1:
                col.addSpacing(9)
                self.picks = PickPanel(self.context, self.pick_dialog)
                self.picks.changed.connect(self._pick_filter)
                self.picks.completed.connect(self._picks_complete)
                self.picks.rating_requested.connect(self.auto_rate)
                self.picks.clear_requested.connect(self.clear_ai_results)
                col.addWidget(self.picks)
                col.addSpacing(4)
                col.addWidget(label("  按星级筛选", "Section"))
            b = button("", lambda value=i: self.filter(value), "Row")
            b.setCheckable(True)
            row = QHBoxLayout(b)
            row.setContentsMargins(9, 0, 10, 0)
            b.setFixedHeight(34)
            badge = label(["全部照片","未评分"][i+1] if i < 1 else f"{i} ★", "Bold")
            if i > 0:
                badge.setProperty("stars", str(i))
            note = ElidedLabel("", "")
            note.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
            note.setMinimumWidth(0)
            count = label("0")
            for child in (badge, note, count):
                child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            row.addWidget(badge)
            row.addWidget(note)
            row.addStretch()
            row.addWidget(count)
            col.addWidget(b)
            self.filters[i] = b, note, count
        self.filters[-1][0].setChecked(True)
        self.above = CheckBox("包含更高星级")
        self.above.setChecked(self.prefs.above)
        self.above.clicked.connect(lambda: self.filter(self._filter))
        col.addSpacing(6)
        col.addWidget(self.above)
        col.addStretch()
        self.clear_stars = button("清空本文件夹评星…", self.clear_folder_ratings, "Row",
                                  "包括被筛选或搜索隐藏的照片。只清除本机评分，可用 Ctrl+Z 撤销。")
        self.clear_stars.setEnabled(False)
        col.addWidget(self.clear_stars)
        dock, actions = bar("Dock")
        actions.setContentsMargins(12, 8, 12, 8)
        self.preferences_button = button("  设置", self.open_settings, "Row", "设置  Ctrl+,")
        self.help_button = button("", self.help, "Tool", "键盘快捷键")
        actions.addWidget(self.preferences_button, 1)
        actions.addWidget(self.help_button)
        rail.addWidget(dock)

    def _header(self):
        self.header, row = bar("Header")
        self.side_button = button("", lambda: self.side.setVisible(self.side.isHidden()), "Tool", "显示或隐藏侧栏")
        row.addWidget(self.side_button)
        self.title = ElidedLabel("照片", "Title", Qt.TextElideMode.ElideMiddle)
        self.title.setMaximumWidth(210)
        row.addWidget(self.title)
        self.count = label("")
        row.addWidget(self.count)
        row.addStretch()
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search_icon = self.search.addAction(icon("search", self.tokens.text_muted),
                                                 QLineEdit.ActionPosition.LeadingPosition)
        self.search_icon.triggered.connect(self.search.setFocus)
        self.search.setPlaceholderText("搜索文件名")
        self.search.setClearButtonEnabled(True)
        self.search.returnPressed.connect(self._focus)
        self.search.setMinimumWidth(116)
        self.search.setMaximumWidth(185)
        self.search.textChanged.connect(self._refilter)
        row.addWidget(self.search)
        self.sort = ComboBox()
        self.sort.setAccessibleName("照片排序")
        self.sort.addItems(SORTS)
        self.sort.setCurrentIndex(self.prefs.sort)
        self.sort.activated.connect(self._refilter)
        self.sort.activated.connect(self._focus)
        row.addWidget(self.sort)
        self.quality = ElidedLabel()
        self.quality.setMaximumWidth(120)
        self.fit = button("适应", lambda: self.viewer.set_zoom(0.))
        self.actual = button("100%", lambda: self.viewer.set_zoom(1.))
        for w in (self.quality, self.fit, self.actual):
            row.addWidget(w)
        self.switch = button("大图", self.toggle_view, "Open", "空格键")
        row.addWidget(self.switch)
        self.more = button("", self.menu, "Tool", "更多操作")
        row.addWidget(self.more)
        self.export = button(" 导出", self.export_dialog, "Primary", "导出 RAW 或交给 Lightroom  Ctrl+E")
        row.addWidget(self.export)

    def _footer(self):
        self.footer = QWidget()
        self.footer.setObjectName("Footer")
        bottom = QVBoxLayout(self.footer)
        bottom.setContentsMargins(14, 7, 14, 8)
        bottom.setSpacing(5)
        top = QHBoxLayout()
        self.status = ElidedLabel("仅显示 RAW")
        self.status.setMinimumWidth(0)
        top.addWidget(self.status, 1)
        self.compare = button("查看同组", self.compare_group, "Open")
        self.compare.hide()
        top.addWidget(self.compare)
        self.position = label("")
        top.addWidget(self.position)
        self.cancel = button("取消任务", self.cancel_task)
        top.addWidget(self.cancel)
        self.cancel.hide()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(116, 560)
        self.slider.setFixedWidth(142)
        self.slider.setValue(self.prefs.size)
        self.slider.setAccessibleName("缩略图大小")
        self.slider.valueChanged.connect(self.view.set_thumbnail_size)
        self.slider.valueChanged.connect(lambda n: self.slider.setToolTip(f"缩略图大小  {n} px"))
        self.slider.setToolTip(f"缩略图大小  {self.slider.value()} px")
        self.view.set_thumbnail_size(self.slider.value())
        top.addWidget(self.slider)
        bottom.addLayout(top)
        row = QHBoxLayout()
        self.back = button("", lambda: self.step(-1), "Tool", "上一张")
        self.next = button("", lambda: self.step(1), "Tool", "下一张")
        row.addWidget(self.back)
        row.addWidget(self.next)
        row.addStretch()
        self.ratings = []
        for i in range(6):
            b = button("", lambda value=i: self.rate(value))
            b.setProperty("stars", str(i))
            b.setProperty("role", "rating")
            b.setCheckable(True)
            row.addWidget(b)
            self.ratings.append(b)
        row.addStretch()
        self.advance = CheckBox("评分后前进")
        for item in (self.advance, self.slider, self.above):
            item.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.advance.setChecked(self.prefs.advance)
        row.addWidget(self.advance)
        bottom.addLayout(row)

    def _update_notes(self):
        for i, b in enumerate(self.ratings):
            b.setText(f"{i}★" if i else "0  清除")
            b.setToolTip(f"{i}   {self.notes[i]}")
            if i:
                self.filters[i][1].setText(self.notes[i])
                self.filters[i][0].setToolTip(f"{i} 星 · {self.notes[i]}")

    def _system_theme(self, *_):
        if self._preview.mode == "system":
            self.apply_appearance(self._preview)

    def apply_appearance(self, prefs):
        self._preview = prefs
        theme = resolve(prefs.mode, prefs.accent)
        if theme != self.tokens:
            self.tokens = theme
            self.setStyleSheet(stylesheet(theme))
        self.view.tokens = theme
        delegate = self.view.itemDelegate()
        delegate.tokens = theme
        delegate.show_names = prefs.show_names
        delegate.show_badges = prefs.show_badges
        self.view.viewport().update()
        canvas = "#000000" if prefs.black_canvas else theme.bg
        self.viewer.setStyleSheet(f"border:none; background:{canvas};")
        for widget, name in (
            (self.side_button, "sidebar"), (self.open_button, "folder"), (self.devices, "drive"),
            (self.more, "more"), (self.help_button, "keyboard"), (self.preferences_button, "gear"),
            (self.back, "left"), (self.next, "right"), (self.switch, "grid" if self.large else "photo"),
            (self.clear_stars, "reset"),
        ):
            set_icon(widget, name, theme.text)
        self.search_icon.setIcon(icon("search", theme.text_muted))
        set_icon(self.export, "export", theme.primary_text)
        set_icon(self.picks.start, "ai", theme.emphasis)
        set_icon(self.picks.rate, "stars", theme.emphasis)

    def current_preferences(self):
        return replace(self.prefs, sort=self.sort.currentIndex(), size=self.slider.value(),
                       above=self.above.isChecked(), advance=self.advance.isChecked())

    def open_settings(self, page=0):
        current = self.current_preferences()
        dialog = SettingsDialog(self, current, page)
        if dialog.exec():
            self.prefs = prefs = dialog.values()
            prefs.save(self.settings)
            self.notes = prefs.notes
            self._update_notes()
            self.apply_appearance(prefs)
            self.slider.setValue(prefs.size)
            self.advance.setChecked(prefs.advance)
            self.above.setChecked(prefs.above)
            self.sort.setCurrentIndex(prefs.sort)
            if (current.learning, current.strength) != (prefs.learning, prefs.strength):
                self._profile_ready()
                if prefs.learning:
                    self.profile_loader.request()
            if (current.sort, current.above) != (prefs.sort, prefs.above):
                self._refilter()
            elif self._current_photo_id and not self._scan_task:
                self._caption(self.model.photo_by_id(self._current_photo_id))
        dialog.deleteLater()
        self._focus()

    def _shortcuts(self):
        for key, fn in (("F", self.fullscreen), ("Tab", self.immersive), ("I", self.details),
                        ("Ctrl+O", self.choose), ("Ctrl+E", self.export_dialog),
                        ("Ctrl+,", self.open_settings)):
            QShortcut(key, self, activated=fn)
        self.empty.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        for key, fn in [("Space", self.toggle_view), ("Ctrl+Z", self.undo)] + [
            (str(i), lambda value=i: self.rate(value)) for i in range(6)
        ]:
            shortcut = QShortcut(key, self.viewer, activated=fn)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)

    def help(self):
        self.open_settings(5)

    def choose(self, folder=None):
        path = QFileDialog.getExistingDirectory(self, "选择照片目录", str(folder or Path.home()))
        if path:
            self.open_path(Path(path))

    def sources(self):
        menu = QMenu(self)
        menu.addSection("可移动设备")
        for device in self.context.devices.list_devices():
            if device.removable:
                menu.addAction(device.name + "   " + device.mount_path,
                               lambda checked=False, path=device.mount_path: self.choose(path))
        menu.addSection("最近打开")
        for project in self.context.projects.list_recent(6):
            menu.addAction(project.source_path, lambda checked=False, p=project: self.open_path(Path(p.source_path)))
        menu.exec(self.devices.mapToGlobal(self.devices.rect().bottomLeft()))

    def menu(self):
        menu = QMenu(self)
        menu.addAction("AI 自动评星…", self.auto_rate).setEnabled(self.picks.rate.isEnabled())
        menu.addAction("清除 AI 结果…", self.clear_ai_results).setEnabled(self.picks.clear.isEnabled())
        menu.addAction("选片偏好…", lambda: self.open_settings(4))
        menu.addAction("千问密钥设置…", lambda: QwenKeyDialog(self).exec())
        menu.addAction("管理 Lightroom 临时副本", self.manage_handoffs)
        menu.addAction("清空本文件夹评星…", self.clear_folder_ratings).setEnabled(self.clear_stars.isEnabled())
        menu.addSeparator()
        for text, fn in [("重新扫描", self.rescan), ("撤销评分    Ctrl+Z", self.undo),
                         ("拍摄信息    I", self.details), ("本地分析", self.run_analysis),
                         ("查看分组", self.show_groups), ("切换全屏    F", self.fullscreen)]:
            menu.addAction(text, fn)
        menu.addSeparator()
        menu.addAction("编辑星级备注…", lambda: self.open_settings(2))
        menu.addAction("设置…    Ctrl+,", lambda: self.open_settings())
        menu.addAction("关于 FrameFlow", lambda: self.open_settings(6))
        menu.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))
        menu.deleteLater()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        name = event.mimeData().urls()[0].toLocalFile()
        if name:
            self.open_path(Path(name) if Path(name).is_dir() else Path(name).parent)

    def _load_last_project(self):
        if self._current_project:
            return
        project = self.context.projects.get(str(self.settings.value("last_project_id", "")))
        if project:
            path = Path(project.source_path)
            if path.is_dir() and volume_identity(path).volume_id == project.source_volume_id:
                self.open_path(path, scan=self.context.config.raw_only)
            else:
                self.hint.setText("上次的照片目录或存储卡不可用，请重新选择。")

    def open_path(self, source, scan=True):
        if self._scan_task or self._analysis_task:
            self.status.setText("请先等待任务完成或取消任务")
            return
        source = Path(source).expanduser().resolve()
        if not source.is_dir():
            self.status.setText("无法打开目录，请检查存储设备")
            return
        batches = Handoffs(self.context.paths.data_dir)
        if (self.context.paths.data_dir.is_relative_to(source) or batches.contains(source)
                or batches.root.is_relative_to(source)):
            self.footer.show()
            self.hint.setText("请选择不包含程序数据目录的照片文件夹")
            self.status.setText(self.hint.text())
            return
        identity = volume_identity(source)
        repo = self.context.projects
        project = repo.find_by_location(source, identity.volume_id, identity.relative_root)
        if project is None:
            project = repo.create(source.name or source.drive, source, identity.volume_id, identity.relative_root)
        else:
            scan = scan or Path(project.source_path) != source
            repo.touch_opened(project.id, source)
            project = repo.get(project.id)
        self._current_project = project
        self.picks.reset()
        self._compare_ids.clear()
        if not self.picks.task:
            self.picks.info.hide()
        self.footer.show()
        self.settings.setValue("last_project_id", project.id)
        self.title.setText(project.name)
        self.title.setToolTip(str(source))
        self._all = []
        self._current_photo_id = None
        self.search.clear()
        self.filter(-1)
        if scan:
            self.rescan()
        else:
            self._reload_photos()
            self._focus()

    def rescan(self):
        project = self._current_project
        if not project or self._scan_task or self._analysis_task:
            return
        path = Path(project.source_path)
        if not path.is_dir() or volume_identity(path).volume_id != project.source_volume_id:
            self.status.setText("源设备已更换，请重新打开目录")
            return
        self._mode(False)
        task = ScanTask(self.context.scan_service, project.id, path, self.context.config.recursive)
        self._scan_task = task
        self.footer.show()
        self._busy(True)
        self.hint.setText("正在读取照片…")
        self.empty_title.setText("正在扫描 RAW")
        self.status.setText("正在扫描…")
        task.signals.progress.connect(self._progress)
        task.signals.finished.connect(self._finished)
        task.signals.failed.connect(self._failed)
        QThreadPool.globalInstance().start(task)

    def _busy(self, busy):
        self.picks.update_counts(self._all, busy)
        self.cancel.setVisible(busy)
        self.clear_stars.setEnabled(not busy and any(p.rating for p in self._all))
        self.stack.setEnabled(not busy)
        self.export.setEnabled(not busy and bool(self._all))
        self.start.setEnabled(not busy)

    def _progress(self, done, total, name):
        self.status.setText(f"正在{'扫描' if self._scan_task else '分析'}   {done} / {total}    {name}")

    def cancel_task(self):
        task = self._scan_task or self._analysis_task
        if task:
            task.cancel()
            self.status.setText("正在取消…")

    def _failed(self, message):
        self._scan_task = self._analysis_task = None
        self._busy(False)
        self.status.setText(message)
        self.hint.setText("任务失败，请重新扫描")

    def _finished(self, summary):
        self._scan_task = self._analysis_task = None
        self._reload_photos()
        self._busy(False)
        self._focus()
        if summary.cancelled or summary.error_message or summary.errors:
            self.status.setText(summary.error_message or ("已取消" if summary.cancelled else f"{summary.errors} 个读取错误"))

    def run_analysis(self):
        if not self._all or self._scan_task or self._analysis_task:
            return
        task = AnalysisTask(self.context.analysis, self._current_project.id, force=True)
        self._analysis_task = task
        self.picks.update_counts(self._all, True)
        self.cancel.show()
        task.signals.progress.connect(self._progress)
        task.signals.finished.connect(self._finished)
        task.signals.failed.connect(self._failed)
        QThreadPool.globalInstance().start(task)

    def show_groups(self):
        if self._current_project and not self._analysis_task and not self._scan_task:
            GroupBrowserDialog(self.context.groups, self.context.photos, self.context.paths, self.tokens, self).exec()

    def pick_dialog(self):
        selected = {self._current_photo_id} if self.large else set(self.view.selected_photo_ids())
        self.picks.launch(self._current_project, self._all, selected)

    def clear_ai_results(self):
        project = self._current_project
        if (not project or self._scan_task or self._analysis_task or self.picks.task
                or not self.picks.clear.isEnabled()):
            return
        visible = [self.model.photo_at(i) for i in range(self.model.rowCount())]
        selected = {self._current_photo_id} if self.large else set(self.view.selected_photo_ids())
        dialog = ClearPicksDialog(project, self._all, visible, selected, self, large=self.large)
        try:
            if (not dialog.exec() or not dialog.photo_ids or self._current_project is not project
                    or self._scan_task or self._analysis_task or self.picks.task):
                return
            try:
                count = clear_picks(self.context.database, project.id, dialog.photo_ids)
            except Exception:
                QMessageBox.warning(self, "清除失败", "本机结果未能清除，请检查数据库或稍后重试。")
                return
            self.picks.reset()
            self._compare_ids.clear()
            self.picks.info.clear()
            self.picks.info.hide()
            self._reload_photos()
            self.status.setText(f"已清除 {count} 张照片的 AI 结果    ·    已有星级保留")
            self.status.setToolTip("")
        finally:
            dialog.deleteLater()
            self._focus()

    def auto_rate(self):
        project = self._current_project
        if (not project or self._scan_task or self._analysis_task or self.picks.task
                or not self.picks.rate.isEnabled()):
            return
        # Keep the reviewed ranks stable if a background profile finishes mid-dialog.
        snapshot = {p.id: replace(p) for p in self._all}
        visible = [snapshot[self.model.photo_at(i).id] for i in range(self.model.rowCount())]
        selected = {self._current_photo_id} if self.large else set(self.view.selected_photo_ids())
        dialog = RatingsDialog(list(snapshot.values()), visible, selected, self.prefs, self)
        try:
            if not dialog.exec() or not dialog.ratings or self._current_project is not project:
                return
            try:
                changed = self.context.selections.fill_unrated(project.id, dialog.ratings)
            except Exception:
                QMessageBox.warning(self, "未能评星", "写入失败，请检查本机数据库或稍后重试。")
                return
            self.prefs = replace(self.prefs, mapping=dialog.rules.mapping)
            self.prefs.save_mapping(self.settings)
            self._reload_photos()
            message = (f"已按 AI 建议评星 {changed} 张    ·    Ctrl+Z 整批撤销" if changed
                       else "没有可填入的照片，已保留原有评分")
            self.status.setText(message)
            self.status.setToolTip(message)
        finally:
            dialog.deleteLater()
            self._focus()

    def _pick_filter(self):
        self._compare_ids.clear()
        if self.prefs.learning and self.picks.best.isChecked():
            self.profile_loader.request()
        self._refilter()
        self._focus()

    def _picks_complete(self, project_id):
        if self._current_project and self._current_project.id == project_id:
            if not self._scan_task:
                self._reload_photos()
        else:
            self.picks.info.hide()

    def compare_group(self):
        photo = self.model.photo_by_id(self._current_photo_id)
        if self._compare_ids:
            self._compare_ids.clear()
        elif photo and photo.pick:
            self._compare_ids.update(photo.pick["members"])
        self._refilter()
        self._focus()

    def _reload_photos(self, focus=None):
        project = self._current_project
        rows = self.context.photos.list_for_project(project.id, sort="capture_asc")
        groups = self.context.groups.group_map(project.id)
        self._all = [p for p in rows if p.scan_status != "MISSING" and (
            not self.context.config.raw_only or Path(p.file_name).suffix.lower() in RAW_EXTENSIONS)]
        try:
            apply_picks(self.context.database, project.id, self._all)
        except Exception:
            self.picks.reset()
            self.picks.info.setText("AI 建议读取失败，可继续人工选片。")
            self.picks.info.show()
        self.profile_loader.invalidate()
        if self.prefs.learning and any(p.pick and p.pick.get("scores") for p in self._all):
            self.profile_loader.request()
        for p in self._all:
            if p.id in groups:
                p.group_id, p.group_type, p.group_size = groups[p.id]
        last = int(self.settings.value(f"last/{project.id}", -1))
        self._refilter(focus=focus or self._current_photo_id or last)

    def _profile_ready(self):
        if not self._all or self._scan_task:
            return
        previous = [p.pick.get("rank") if p.pick else None for p in self._all]
        strength = self.prefs.strength if self.prefs.learning else 0
        personalize(self._all, self.profile_loader.profile, strength)
        if previous == [p.pick.get("rank") if p.pick else None for p in self._all]:
            return
        if self.picks.best.isChecked() and not self._compare_ids:
            self._refilter()
        else:
            self.view.viewport().update()
            photo = self.model.photo_by_id(self._current_photo_id)
            if photo:
                self._caption(photo)

    def filter(self, value):
        self._compare_ids.clear()
        if value == -1:
            self.picks.reset()
        self._filter = value
        for i, (b, _, _) in self.filters.items():
            b.setChecked(i == value)
        self._refilter()
        self._focus()

    def _visible(self, photo):
        if self._compare_ids:
            return photo.id in self._compare_ids
        if not self.picks.matches(photo):
            return False
        level = self._filter
        return (level == -1 or photo.rating == level or
                (level > 0 and self.above.isChecked() and photo.rating > level)) and (
                self.search.text().casefold().strip() in photo.file_name.casefold())

    def _refilter(self, *args, focus=None):
        if args and self.sender() == self.search:
            self._compare_ids.clear()
        rows = [p for p in self._all if self._visible(p)]
        sort = self.sort.currentIndex()
        if sort == 1:
            rows.reverse()
        elif sort == 2:
            rows.sort(key=lambda p: p.file_name.casefold())
        elif sort == 3:
            rows.sort(key=lambda p: -p.rating)
        old = self.view.currentIndex().row()
        keep = focus or self._current_photo_id
        self.model.set_photos(rows)
        self._counts()
        self._mode(self.large and bool(rows))
        if rows:
            row = self.model.row_for_id(keep)
            self._select(row if row >= 0 else max(0, min(old, len(rows)-1)))
        else:
            self.compare.hide()
            self._current_photo_id = None
            self.position.clear()
            self.status.setText("仅显示 RAW")
            self.empty_title.setText("没有匹配的照片" if self._all else
                                     "此目录没有 RAW 照片" if self._current_project else "从一组照片开始")
            self.hint.setText("切换星级或清除搜索条件" if self._all else "选择相机卡中的文件夹，原片留在卡上。")
            self.start.setText("显示全部照片" if self._all else "打开照片文件夹")
        self.export.setEnabled(bool(self._all) and not self._scan_task)

    def clear_filters(self):
        self.search.clear()
        self.filter(-1)

    def _counts(self):
        self.picks.update_counts(self._all, bool(self._scan_task or self._analysis_task))
        counts = Counter(p.rating for p in self._all)
        self.clear_stars.setEnabled(not (self._scan_task or self._analysis_task) and len(self._all) > counts[0])
        for i, (_, _, count) in self.filters.items():
            n = len(self._all) if i < 0 else counts[i]
            if i > 0 and self.above.isChecked():
                n = sum(counts[j] for j in range(i,6))
            count.setText(str(n))
        self.count.setText(f"{self.model.rowCount()} 张")
        self.count.setToolTip(f"共 {len(self._all)} 张，已评分 {len(self._all)-counts[0]} 张")

    @property
    def large(self):
        return self.stack.currentWidget() == self.viewer

    def _mode(self, large):
        if not large:
            self.viewer.reset()
        self.stack.setCurrentWidget(self.viewer if large else self.view if self.model.rowCount() else self.empty)
        self.switch.setText(" 网格" if large else " 大图")
        set_icon(self.switch, "grid" if large else "photo", self.tokens.text)
        self.switch.setEnabled(bool(self.model.rowCount()))
        for w in (self.fit, self.actual, self.quality):
            w.setVisible(large)
        for w in (self.search, self.sort, self.slider):
            w.setVisible(not large)
        self.footer.setVisible(not self._immersive)
        for b in self.ratings:
            b.setEnabled(bool(self.model.rowCount()))
            b.setChecked(False)
        if not self.model.rowCount():
            self.back.setEnabled(False)
            self.next.setEnabled(False)
            self.export.setEnabled(False)

    def toggle_view(self):
        if not self.model.rowCount() or self._scan_task:
            return
        self._mode(not self.large)
        index = self.view.currentIndex()
        if index.isValid():
            self._select(index.row())
        else:
            self._select(0)
        self._focus()

    def _focus(self, *_):
        self.stack.currentWidget().setFocus()

    def _select(self, row):
        if not 0 <= row < self.model.rowCount():
            return
        index = self.model.index(row, 0)
        if index == self.view.currentIndex():
            self._current(self.model.photo_at(row).id)
        else:
            self.view.setCurrentIndex(index)
        if not self.large:
            self.view.scrollTo(index)

    def step(self, delta):
        if self._scan_task:
            return
        self._select(self.view.currentIndex().row()+delta)
        self._focus()

    def _current(self, photo_id):
        photo = self.model.photo_by_id(photo_id)
        if not photo:
            return
        self._current_photo_id = photo_id
        self.settings.setValue(f"last/{photo.project_id}", photo_id)
        row = self.model.row_for_id(photo_id)
        self.position.setText(f"{row+1}  /  {self.model.rowCount()}")
        self.back.setEnabled(row > 0)
        self.next.setEnabled(row+1 < self.model.rowCount())
        self._caption(photo)
        if self.large:
            self.viewer.load(photo, self.model.thumbnail_for(photo_id),
                             [self.model.photo_at(row+1), self.model.photo_at(row-1)])

    def _caption(self, photo):
        for i, b in enumerate(self.ratings):
            b.setChecked(photo.rating == i)
        items = [photo.file_name, photo.camera_model, f"{photo.focal_length:g} mm" if photo.focal_length else "",
                 f"ƒ/{photo.aperture:g}" if photo.aperture else "", photo.shutter_speed,
                 f"ISO {photo.iso}" if photo.iso else "", self.notes[photo.rating]]
        self.compare.setVisible(bool(self._compare_ids or (photo.pick and len(photo.pick["members"]) > 1)))
        if self._compare_ids:
            self.compare.setText("返回筛选")
        elif photo.pick:
            self.compare.setText(f"查看同组 {len(photo.pick['members'])} 张")
        self.status.setToolTip("")
        if photo.pick:
            result = photo.pick
            memo = ("组内结果不全" if result.get("incomplete") else
                    "建议复核" if result["review"] else "不同画面" if result["mixed"] else "")
            if "original_rank" in result:
                old = ("普通", "首选", "备选")[result["original_rank"]]
                new = ("普通", "首选", "备选")[result["rank"]]
                memo = f"按偏好调整为{new}（原为{old}）"
            advice = f"AI {result['grade']}   {result['reason']}"
            self.status.setToolTip(f"{result['model']}   {advice}   {memo}".strip())
            items = [photo.file_name, advice, memo, self.notes[photo.rating]]
        self.status.setText("    ·    ".join(x for x in items if x))

    def rate(self, value):
        if self._scan_task or not self._current_photo_id:
            return
        ids = [self._current_photo_id] if self.large else self.view.selected_photo_ids() or [self._current_photo_id]
        row = self.model.row_for_id(self._current_photo_id)
        go = len(ids) == 1 and self.advance.isChecked()
        self.context.selections.set_rating(ids, value, learn=self.prefs.learning)
        self.profile_loader.invalidate()
        hidden = False
        for photo_id in ids:
            p = self.model.photo_by_id(photo_id)
            p.rating = value
            hidden |= not self._visible(p)
            idx = self.model.index(self.model.row_for_id(photo_id), 0)
            self.model.dataChanged.emit(idx, idx)
        if hidden:
            self._refilter()
        else:
            self._counts()
            self._caption(self.model.photo_at(row))
            if go and row + 1 < self.model.rowCount():
                self.step(1)
        self._focus()

    def clear_folder_ratings(self):
        project = self._current_project
        if not project or self._scan_task or self._analysis_task:
            return
        ids = [p.id for p in self._all if p.rating]
        if not ids:
            return
        confirm = QMessageBox(self)
        confirm.setWindowTitle("清空本文件夹评星")
        confirm.setTextFormat(Qt.TextFormat.PlainText)
        confirm.setText(f"清空「{project.name}」中 {len(ids)} 张照片的评星？")
        confirm.setInformativeText(
            f"{project.source_path}\n\n包括当前搜索、筛选隐藏的照片。只清除 FrameFlow 本机评分，"
            "不修改原片、导出副本或 Lightroom 中的星级。\n可按 Ctrl+Z 一次恢复。"
        )
        clear = confirm.addButton("清空评星", QMessageBox.ButtonRole.DestructiveRole)
        cancel = confirm.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        confirm.setDefaultButton(cancel)
        confirm.setEscapeButton(cancel)
        confirm.exec()
        if confirm.clickedButton() != clear or self._current_project is not project:
            return
        n = self.context.selections.set_rating(ids, 0)
        if not self.model.rowCount():
            self.clear_filters()
        elif self._filter > 0:
            self.filter(-1)
        self._reload_photos()
        self.status.setText(f"已清空 {n} 张照片的评星    ·    Ctrl+Z 恢复")
        self._focus()

    def undo(self):
        if not self._current_project or self._scan_task:
            return
        n = self.context.selections.undo_last(self._current_project.id, ratings_only=True)
        if n:
            self._reload_photos()
        self.status.setText(f"已撤销 {n} 张照片的评分" if n else "当前项目没有可撤销的评分")
        self._focus()

    def details(self):
        p = self.model.photo_by_id(self._current_photo_id)
        if p:
            lines = [self.status.text(), p.dimensions, p.capture_time, p.lens_model, p.file_path, p.error_message]
            if p.pick and valid_scores(p.pick.get("scores")):
                lines.append("\n千问分项参考分（满分 100）")
                lines.extend(f"{name}    {value if value is not None else '不适用'}"
                             for name, value in zip(DIMENSIONS, p.pick["scores"]))
            info = QMessageBox(self)
            info.setWindowTitle(p.file_name)
            info.setTextFormat(Qt.TextFormat.PlainText)
            info.setText("\n".join(x for x in lines if x))
            info.exec()

    def manage_handoffs(self):
        HandoffDialog(Handoffs(self.context.paths.data_dir), self, self.context.lightroom).exec()

    def export_dialog(self):
        if not self._all or self._scan_task:
            return
        dialog = ExportDialog(self.context.exports, self._current_project, self._all,
                              self, self.context.lightroom, self.notes, self.settings, self.context.paths.data_dir)
        dialog.exec()
        self._focus()

    def fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()
        self._focus()

    def immersive(self):
        if not self._immersive:
            self._side_visible = not self.side.isHidden()
        self._immersive = not self._immersive
        self.side.setVisible(not self._immersive and self._side_visible)
        self.header.setVisible(not self._immersive)
        self.footer.setVisible(not self._immersive)
        self._focus()

    def keyPressEvent(self, event):
        if (event.key() == Qt.Key.Key_Z and event.modifiers() == Qt.KeyboardModifier.ControlModifier
                and not self.search.hasFocus()):
            # A batch can empty a filter and move focus away from the grid.
            self.undo()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            if self._immersive:
                self.immersive()
            elif self.isFullScreen():
                self.fullscreen()
            elif self.large:
                self.toggle_view()
            else:
                self.view.clearSelection()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        self.picks.cancel()
        self.cancel_task()
        self.settings.setValue("ui/size", self.slider.value())
        self.settings.setValue("ui/advance", self.advance.isChecked())
        self.settings.setValue("ui/above", self.above.isChecked())
        self.settings.setValue("ui/sort", self.sort.currentIndex())
        self.settings.sync()
        self.viewer.reset()
        self.viewer.pool.waitForDone()
        self.context.thumbnail_service.pool.waitForDone()
        QThreadPool.globalInstance().waitForDone()
        super().closeEvent(event)
