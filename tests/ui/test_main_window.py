from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QSettings, Qt
from PySide6.QtWidgets import QMessageBox


from frameflow.app_context import AppContext

from frameflow.ai.service import AIService
from frameflow.config import AppConfig
from frameflow.core.analysis.grouping import GroupService
from frameflow.core.analysis.service import AnalysisService
from frameflow.core.export.service import ExportService
from frameflow.core.integrations.lightroom import LightroomIntegration
from frameflow.core.image.thumbnails import ThumbnailGenerator
from frameflow.core.scanner.service import ScanService
from frameflow.core.selection.service import SelectionService
from frameflow.core.storage.device import create_device_manager
from frameflow.core.tasks.runner import ThumbnailService
from frameflow.db.repository import PhotoRepository, ProjectRepository
from frameflow.db.session import Database
from frameflow.paths import AppPaths
from frameflow.ui.dialogs.group_dialog import GroupBrowserDialog
from frameflow.ui.main_window import MainWindow
from tests.helpers import make_jpeg, make_pattern_jpeg


def make_context(tmp_path: Path) -> tuple[AppContext, Database]:
    paths = AppPaths.create(tmp_path / "data")
    database = Database(paths.db_path)
    database.create_schema()
    projects = ProjectRepository(database)
    photos = PhotoRepository(database)
    selections = SelectionService(database)
    config = AppConfig()
    generator = ThumbnailGenerator(paths, size=config.thumbnail_size)
    groups = GroupService(database)
    analysis = AnalysisService(database, photos, groups, generator)
    ai = AIService(database, photos, generator)
    thumbnail_service = ThumbnailService(generator, photos, max_threads=2)
    context = AppContext(
        paths=paths,
        config=config,
        database=database,
        projects=projects,
        photos=photos,
        selections=selections,
        groups=groups,
        analysis=analysis,
        ai=ai,
        exports=ExportService(),
        lightroom=LightroomIntegration(),
        devices=create_device_manager(),
        thumbnail_generator=generator,
        thumbnail_service=thumbnail_service,
        scan_service=ScanService(projects, photos, config),
        settings=QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat),
    )
    return context, database


def test_main_window_opens_real_scan(qtbot, tmp_path: Path):
    context, database = make_context(tmp_path)
    root = tmp_path / "photos"
    make_jpeg(root / "a.jpg", size=(800, 600))
    make_jpeg(root / "b.jpg", size=(640, 480), color=(120, 80, 60))

    window = MainWindow(context)
    qtbot.addWidget(window)
    window.show()
    window.open_path(root, scan=True)
    qtbot.waitUntil(
        lambda: window._scan_task is None and window.model.rowCount() == 2,
        timeout=20000,
    )

    assert window.title.text() == "photos"
    assert window.count.text().startswith("2 ")
    assert window.status.text().startswith(("a.jpg", "b.jpg"))

    first = window.model.photo_at(0)
    assert first is not None
    qtbot.waitUntil(lambda: window.model.thumbnail_for(first.id) is not None, timeout=15000)
    assert window.view.gridSize().width() > 110

    window.close()
    database.dispose()


def test_empty_state_and_no_fake_photos(qtbot, tmp_path: Path):
    context, database = make_context(tmp_path)
    window = MainWindow(context)
    qtbot.addWidget(window)
    window.show()
    assert window.model.rowCount() == 0
    assert window.stack.currentWidget() is window.empty
    assert not window.export.isEnabled()
    window.close()
    database.dispose()


def test_project_restores_after_window_reopen(qtbot, tmp_path: Path):
    context, database = make_context(tmp_path)
    root = tmp_path / "photos"
    make_jpeg(root / "a.jpg")
    make_jpeg(root / "b.jpg")

    first_window = MainWindow(context)
    qtbot.addWidget(first_window)
    first_window.show()
    first_window.open_path(root, scan=True)
    qtbot.waitUntil(
        lambda: first_window._scan_task is None and first_window.model.rowCount() == 2,
        timeout=20000,
    )
    project_id = first_window._current_project.id if first_window._current_project else None
    assert project_id
    first_window.close()

    second_window = MainWindow(context)
    qtbot.addWidget(second_window)
    second_window.show()
    second_window._load_last_project()
    qtbot.waitUntil(lambda: second_window.model.rowCount() == 2, timeout=10000)
    assert second_window.title.text() == "photos"
    assert second_window._current_project is not None
    assert second_window._current_project.id == project_id
    second_window.close()
    database.dispose()


def test_shortcuts_multi_select_filter_and_undo(qtbot, tmp_path: Path):
    context, database = make_context(tmp_path)
    root = tmp_path / "photos"
    for index in range(3):
        make_jpeg(root / f"{index}.jpg", color=(index * 40, 80, 120))

    window = MainWindow(context)
    qtbot.addWidget(window)
    window.show()
    window.open_path(root, scan=True)
    qtbot.waitUntil(
        lambda: window._scan_task is None and window.model.rowCount() == 3,
        timeout=20000,
    )
    view = window.view
    view.setFocus()
    view.setCurrentIndex(window.model.index(0, 0))
    window.advance.setChecked(False)
    qtbot.keyClick(view, Qt.Key.Key_5)
    view.selectionModel().select(
        window.model.index(1, 0), QItemSelectionModel.SelectionFlag.Select)
    qtbot.keyClick(view, Qt.Key.Key_2)
    assert [window.model.photo_at(i).rating for i in range(3)] == [2, 2, 0]
    qtbot.keyClick(view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert [window.model.photo_at(i).rating for i in range(3)] == [5, 0, 0]
    window.filter(3)
    assert window.model.rowCount() == 1
    assert window.model.photo_at(0).rating == 5
    window.close()
    second = MainWindow(context)
    qtbot.addWidget(second)
    second.show()
    second._load_last_project()
    assert second.model.photo_at(0).rating == 5
    second.close()
    database.dispose()


def test_clear_folder_ratings_is_scoped_confirmed_and_undoable(qtbot, tmp_path, monkeypatch):
    context, database = make_context(tmp_path)
    window = MainWindow(context, restore=False)
    qtbot.addWidget(window)
    window.show()
    for folder, count in (("other", 1), ("event", 3)):
        root = tmp_path / folder
        for i in range(count):
            make_jpeg(root / f"{i}.jpg", color=(i * 40, 80, 120))
        window.open_path(root, scan=True)
        qtbot.waitUntil(lambda: window._scan_task is None and window.model.rowCount() == count)
        if folder == "other":
            other = window._all[0].id
            context.selections.set_rating([other], 3)
    ids = [p.id for p in window._all]
    context.selections.set_rating([ids[0]], 5)
    context.selections.set_rating([ids[1]], 2)
    window._reload_photos()
    window.filter(4)
    window.search.setText(window._all[0].file_name)
    assert window.model.rowCount() == 1
    monkeypatch.setattr(QMessageBox, "exec", lambda box: box.defaultButton().click())
    window.clear_stars.click()
    assert [p.rating for p in window._all] == [5, 2, 0]

    def confirm(box):
        assert "event" in box.text() and "2 张" in box.text()
        next(b for b in box.buttons() if box.buttonRole(b) == QMessageBox.ButtonRole.DestructiveRole).click()

    monkeypatch.setattr(QMessageBox, "exec", confirm)
    window.clear_stars.click()
    assert [p.rating for p in window._all] == [0, 0, 0]
    assert not window.clear_stars.isEnabled()
    assert window.filters[0][2].text() == "3"
    assert context.selections.get(other).rating == 3
    qtbot.keyClick(window.view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert [p.rating for p in window._all] == [5, 2, 0]
    assert window.clear_stars.isEnabled() and context.selections.get(other).rating == 3
    window.close()
    database.dispose()


def test_select_all_and_invert(qtbot, tmp_path: Path):
    context, database = make_context(tmp_path)
    root = tmp_path / "photos"
    for index in range(3):
        make_jpeg(root / f"{index}.jpg")
    window = MainWindow(context)
    qtbot.addWidget(window)
    window.show()
    window.open_path(root, scan=True)
    qtbot.waitUntil(lambda: window._scan_task is None and window.model.rowCount() == 3, timeout=20000)
    view = window.view
    view.setFocus()
    qtbot.keyClick(view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert len(view.selected_photo_ids()) == 3
    qtbot.keyClick(view, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
    assert len(view.selected_photo_ids()) == 0
    view.setCurrentIndex(window.model.index(0, 0))
    qtbot.keyClick(view, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
    assert len(view.selected_photo_ids()) == 2
    window.close()
    database.dispose()


def test_local_analysis_and_group_dialog(qtbot, tmp_path: Path):
    context, database = make_context(tmp_path)
    root = tmp_path / "photos"
    make_pattern_jpeg(root / "a.jpg")
    make_pattern_jpeg(root / "a_copy.jpg")
    window = MainWindow(context)
    qtbot.addWidget(window)
    window.show()
    window.open_path(root, scan=True)
    qtbot.waitUntil(lambda: window._scan_task is None and window.model.rowCount() == 2, timeout=20000)
    window.run_analysis()
    qtbot.waitUntil(lambda: window._analysis_task is None, timeout=30000)
    photo = window.model.photo_at(0)
    assert photo is not None
    qtbot.waitUntil(lambda: window.model.photo_at(0).sharpness is not None, timeout=10000)
    photo = window.model.photo_at(0)
    assert photo.group_type == "DUPLICATE"
    assert photo.group_size == 2
    dialog = GroupBrowserDialog(
        context.groups,
        context.photos,
        context.paths,
        window.tokens,
        window,
    )
    assert dialog.group_list.count() >= 1
    dialog.close()
    window.close()
    database.dispose()


def test_viewer_ratings_and_zoom(qtbot, tmp_path):
    context, database = make_context(tmp_path)
    root = tmp_path / "photos"
    for i in range(3):
        make_jpeg(root / f"{i}.jpg", size=(900, 600))
    window = MainWindow(context)
    qtbot.addWidget(window)
    window.show()
    window.open_path(root)
    qtbot.waitUntil(lambda: window.model.rowCount() == 3)
    window.slider.setValue(116)
    qtbot.wait(80)
    small = window.view.visualRect(window.model.index(0,0))
    window.slider.setValue(420)
    qtbot.wait(80)
    assert window.view.visualRect(window.model.index(0,0)).width() > small.width()*2
    qtbot.keyClick(window.view, Qt.Key.Key_Space)
    assert window.large
    window.viewer.set_zoom(1.)
    qtbot.waitUntil(lambda: window.viewer.full, timeout=10000)
    assert window.viewer.item.pixmap().width() == 900
    qtbot.keyClick(window.viewer, Qt.Key.Key_4)
    assert window.view.currentIndex().row() == 1
    assert window.model.photo_at(0).rating == 4
    qtbot.keyClick(window.viewer, Qt.Key.Key_Left)
    assert window.view.currentIndex().row() == 0
    qtbot.keyClick(window.viewer, Qt.Key.Key_Escape)
    assert not window.large
    window.close()
    database.dispose()


def test_two_thousand_rows_stay_virtualized(qtbot, tmp_path: Path):
    context, database = make_context(tmp_path)
    root = tmp_path / "photos"
    for index in range(2000):
        make_jpeg(root / f"IMG_{index:04d}.jpg", size=(96, 72), color=(index % 255, 80, 120))

    window = MainWindow(context)
    qtbot.addWidget(window)
    window.show()
    window.open_path(root, scan=True)
    qtbot.waitUntil(
        lambda: window._scan_task is None and window.model.rowCount() == 2000,
        timeout=40000,
    )
    assert window.model.rowCount() == 2000
    qtbot.wait(200)
    bar = window.view.verticalScrollBar()
    assert bar.maximum() > 0
    bar.setValue(bar.maximum())
    qtbot.wait(100)
    assert window.model.rowCount() == 2000
    window.close()
    database.dispose()
