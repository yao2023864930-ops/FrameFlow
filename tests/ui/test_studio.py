from dataclasses import replace
import json
from pathlib import Path

import pytest
from PySide6.QtCore import QItemSelectionModel, QSettings, QTimer, Qt
from PySide6.QtWidgets import QApplication, QDialog
from sqlalchemy import select

from frameflow.ai.picks import Options, PickRun
from frameflow.ai.qwen import DETAIL, Receipt
from frameflow.db.models import Photo, SelectionHistory
from frameflow.ui.dialogs.pick_dialog import ClearPicksDialog, PickDialog
from frameflow.ui.dialogs.export_dialog import ExportDialog
from frameflow.ui.dialogs.ratings_dialog import RatingsDialog
from frameflow.ui.dialogs.settings_dialog import SettingsDialog
from frameflow.ui.main_window import MainWindow
from frameflow.ui.preferences import Preferences
from frameflow.ui.theme.appearance import DEFAULT_ACCENT
from tests.helpers import make_jpeg
from tests.ui.test_main_window import make_context


class LocalAnswers:
    def compare(self, model, images, independent):
        assert len(images) == 5
        return Receipt(json.dumps(dict(mixed=False, photos=[
            dict(id=i+1, grade=grade, rank=(i+1 if i < 2 else 0), reason="本地测试")
            for i, grade in enumerate(("好", "一般", "差", "好", "一般"))])), 200, 200)

    def close(self):
        pass


@pytest.fixture
def studio(qtbot, tmp_path):
    context, db = make_context(tmp_path)
    folder = tmp_path / "test-album"
    folder.mkdir()
    for i in range(6):
        make_jpeg(folder / f"test-{i}.jpg", size=(400, 300), color=(80, 130, 160))
    window = MainWindow(context, restore=False)
    qtbot.addWidget(window)
    window.show()
    window.open_path(folder)
    qtbot.waitUntil(lambda: not window._scan_task and window.model.rowCount() == 6)
    project = window._current_project
    run = PickRun(db, context.thumbnail_generator, project, window._all[:5], Options(),
                  client=LocalAnswers()).run()
    assert run.done == 5
    window._reload_photos()
    yield window
    window.close()
    db.dispose()


def test_batch_confirm_undo_and_no_unrequested_upload(studio, qtbot, monkeypatch):
    win = studio
    selections = win.context.selections
    ids = [p.id for p in win._all]
    selections.set_rating(ids[0:1], 2)
    win._reload_photos()
    assert win.picks.rate.isEnabled()
    monkeypatch.setattr("frameflow.ai.picks.load_key", lambda: pytest.fail("unexpected cloud request"))

    def confirm():
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, RatingsDialog)
        assert dialog.ratings == {ids[1]: 3, ids[2]: 1, ids[3]: 5, ids[4]: 3}
        dialog.rules.fields[1].setCurrentIndex(4)
        dialog.preview.click()
        assert dialog.details.count() == 4
        dialog.apply.click()

    QTimer.singleShot(0, confirm)
    win.picks.rate.click()
    assert [p.rating for p in win._all] == [2, 4, 1, 5, 4, 0]
    assert Preferences.read(win.settings).mapping == (5, 4, 1)
    with win.context.database.session() as session:
        rows = session.scalars(select(SelectionHistory).order_by(SelectionHistory.id)).all()
    assert len(rows) == 5 and len({r.batch_id for r in rows[1:]}) == 1
    assert all(r.action == "rating" for r in rows)
    qtbot.keyClick(win.view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert [p.rating for p in win._all] == [2, 0, 0, 0, 0, 0]
    assert all(p.pick for p in win._all[:5])


def test_scopes_skip_only_best_and_cancel(studio, qtbot):
    win = studio
    photos = win._all
    ids = [p.id for p in photos]
    dlg = RatingsDialog(photos, photos[:4], {ids[1], ids[2]}, win.prefs, win)
    qtbot.addWidget(dlg)
    assert dlg.ratings == {ids[1]: 3, ids[2]: 1}
    dlg.scope.setCurrentIndex(1)
    assert len(dlg.ratings) == 4 and ids[4] not in dlg.ratings
    dlg.scope.setCurrentIndex(2)
    assert len(dlg.ratings) == 5 and ids[-1] not in dlg.ratings
    dlg.best.setChecked(True)
    assert dlg.ratings == {ids[0]: 5, ids[1]: 3}
    dlg.rules.fields[0].setCurrentIndex(0)
    dlg.rules.fields[1].setCurrentIndex(0)
    assert not dlg.apply.isEnabled() and not dlg.ratings
    dlg.cancel.click()
    QTimer.singleShot(0, lambda: QApplication.activeModalWidget().reject())
    win.picks.rate.click()
    assert not any(p.rating for p in win._all)
    assert win.context.selections.undo_last(win._current_project.id) == 0


def test_fill_checks_fresh_database_state_and_does_not_cross_projects(studio):
    win = studio
    ctx = win.context
    project = win._current_project
    ids = [p.id for p in win._all]
    other_folder = Path(project.source_path).parent / "other"
    other_folder.mkdir()
    make_jpeg(other_folder / "extra.jpg")
    other = ctx.projects.create("other", other_folder, "vol", "other")
    ctx.scan_service.scan(other.id, other_folder, False)
    outsider = ctx.photos.list_for_project(other.id)[0].id
    with ctx.database.write_session() as session:
        session.get(Photo, ids[1]).scan_status = "MISSING"
        session.get(Photo, ids[2]).scan_status = "REPLACED"
    ctx.selections.set_rating([ids[0]], 4)
    ctx.selections.set_favorite([ids[3]], True)
    with pytest.raises(ValueError):
        ctx.selections.fill_unrated(project.id, {ids[3]: 0})
    assert ctx.selections.fill_unrated(project.id, {
        ids[0]: 5, ids[1]: 5, ids[2]: 5, ids[3]: 2, outsider: 5,
    }) == 1
    assert ctx.selections.fill_unrated(project.id, {ids[0]: 5, ids[3]: 1}) == 0
    assert ctx.selections.get(ids[0]).rating == 4
    assert ctx.selections.get(outsider).rating == 0
    assert ctx.selections.undo_last(project.id, ratings_only=True) == 1
    assert ctx.selections.get(ids[3]).is_favorite
    assert ctx.selections.get(ids[3]).rating == 0


def test_undo_from_empty_filter(studio, qtbot):
    win = studio
    win.filter(0)
    win.picks.buttons["好"].click()
    assert win.model.rowCount() == 2
    QTimer.singleShot(0, lambda: QApplication.activeModalWidget().apply.click())
    win.picks.rate.click()
    assert win.model.rowCount() == 0
    qtbot.keyClick(win.empty, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert win.model.rowCount() == 2
    assert not any(p.rating for p in win._all)


def test_clear_picks_folder_preserves_ratings_and_files_on_reopen(studio, qtbot, monkeypatch):
    win = studio
    monkeypatch.setattr("frameflow.ai.picks.load_key", lambda: pytest.fail("unexpected cloud request"))
    win.context.selections.set_rating([win._all[0].id], 2)
    win._reload_photos()
    QTimer.singleShot(0, lambda: QApplication.activeModalWidget().apply.click())
    win.picks.rate.click()
    stars = [2, 3, 1, 5, 3, 0]
    assert [p.rating for p in win._all] == stars
    folder = Path(win._current_project.source_path)
    originals = {p: p.read_bytes() for p in folder.iterdir()}
    win.picks.buttons["好"].click()
    win.picks.best.click()
    win.compare.click()
    assert win._compare_ids
    win.picks.info.setText("完成 5 张")
    win.picks.info.show()

    def clear_all():
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, ClearPicksDialog)
        dialog.scope.setCurrentIndex(dialog.scope.count() - 1)
        assert len(dialog.photo_ids) == 5 and dialog.cancel.isDefault()
        assert dialog.summary.text().split() == ["好", "2", "张", "一般", "2", "张", "差", "1", "张"]
        dialog.confirm.click()

    QTimer.singleShot(0, clear_all)
    win.picks.clear.click()
    assert win.model.rowCount() == 6 and not any(p.pick for p in win._all)
    assert not win.picks.grade and not win.picks.best.isChecked() and not win._compare_ids
    assert not win.picks.info.isVisible() and not win.picks.controls.isVisible()
    assert win.picks.clear.isHidden() and not win.picks.rate.isEnabled() and win.picks.start.isEnabled()
    assert "5 张" in win.status.text() and not win.status.toolTip() and win.compare.isHidden()
    assert [p.rating for p in win._all] == stars
    other = MainWindow(win.context, restore=False)
    qtbot.addWidget(other)
    other.open_path(folder, scan=False)
    assert not any(p.pick for p in other._all) and [p.rating for p in other._all] == stars
    assert win.context.selections.undo_last(win._current_project.id, ratings_only=True) == 4
    assert {p: p.read_bytes() for p in folder.iterdir()} == originals


def test_clear_picks_scopes_cancel_and_multiselect(studio, qtbot):
    win = studio
    photos = win._all
    ids = [p.id for p in photos]
    dlg = ClearPicksDialog(win._current_project, photos, photos, {ids[-1]}, win, large=True)
    qtbot.addWidget(dlg)
    assert dlg.scope.currentIndex() == 0 and not dlg.confirm.isEnabled() and not dlg.photo_ids
    dlg.scope.setCurrentIndex(1)
    assert dlg.photo_ids == set(ids[:5])
    dlg.cancel.click()
    QTimer.singleShot(0, lambda: QApplication.activeModalWidget().cancel.click())
    win.picks.clear.click()
    assert sum(bool(p.pick) for p in photos) == 5
    win.view.selectionModel().select(win.model.index(2, 0), QItemSelectionModel.SelectionFlag.Select)

    def clear_selected():
        dialog = QApplication.activeModalWidget()
        assert dialog.photo_ids == {ids[0], ids[2]}
        dialog.confirm.click()

    QTimer.singleShot(0, clear_selected)
    win.picks.clear.click()
    assert [p.id for p in win._all if p.pick] == [ids[1], ids[3], ids[4]]
    assert win.picks.clear.isVisible() and win.picks.rate.isEnabled()
    win.picks.best.click()
    assert win.model.rowCount() == 6
    win.picks.buttons["一般"].click()
    assert win.model.rowCount() == 2
    QTimer.singleShot(0, lambda: QApplication.activeModalWidget().confirm.click())
    win.picks.clear.click()
    assert win.model.rowCount() == 6 and [p.id for p in win._all if p.pick] == [ids[3]]
    assert win.picks.buttons["好"].text() == "好\n1"
    assert win.picks.buttons["一般"].text() == "一般\n0"
    assert not win.compare.isVisible()


def test_clear_picks_refuses_busy_or_failed_write(studio, monkeypatch):
    win = studio
    win.picks.update_counts(win._all, True)
    assert not win.picks.clear.isEnabled()
    win.picks.update_counts(win._all, False)
    win.search.setText(win._all[1].file_name)
    errors = []

    def fail(*args):
        raise OSError("locked")

    monkeypatch.setattr("frameflow.ui.main_window.clear_picks", fail)
    monkeypatch.setattr("frameflow.ui.main_window.QMessageBox.warning",
                        lambda parent, title, body: errors.append(title))
    QTimer.singleShot(0, lambda: QApplication.activeModalWidget().confirm.click())
    win.picks.clear.click()
    assert errors == ["清除失败"] and win.model.rowCount() == 1
    assert win.model.photo_at(0).pick and win.picks.clear.isEnabled()


def test_theme_preview_cancel_settings_persist_and_consent(studio, qtbot, monkeypatch):
    win = studio
    orig = win.current_preferences()
    dlg = SettingsDialog(win, orig)
    qtbot.addWidget(dlg)
    dlg.show()
    dlg.modes.button(1).click()
    dlg.set_color("#9B3174")
    dlg.names.click()
    dlg.badges.click()
    dlg.black.click()
    assert win.tokens.light and win.tokens.accent == "#9B3174"
    assert not win.view.itemDelegate().show_names
    assert not win.view.itemDelegate().show_badges
    assert "#000000" in win.viewer.styleSheet()
    dlg.reject()
    assert win.view.itemDelegate().show_names and not win.tokens.light
    assert win.current_preferences() == orig

    def edit():
        cfg = QApplication.activeModalWidget()
        cfg.modes.button(1).click()
        cfg.set_color("#9B3174")
        cfg.advance.setChecked(False)
        cfg.above.setChecked(False)
        cfg.remember.setChecked(False)
        cfg.restore.setChecked(False)
        cfg.sort.setCurrentIndex(3)
        cfg.thumbnail_size.setValue(340)
        cfg.fields[2].setText("现场")
        cfg.rules.fields[2].setCurrentIndex(0)
        cfg.model.setCurrentIndex(cfg.model.findData(DETAIL))
        cfg.budget.setValue(.25)
        cfg.refine.setChecked(True)
        cfg.save.click()

    QTimer.singleShot(0, edit)
    win.preferences_button.click()
    assert win.sort.currentIndex() == 3 and win.slider.value() == 340
    assert not win.advance.isChecked() and not win.above.isChecked()
    saved = Preferences.read(win.settings)
    assert saved == win.current_preferences()
    assert saved.mode == "light" and saved.accent == "#9B3174"
    assert saved.notes[3] == "现场" and saved.mapping == (5, 3, 0)
    assert not saved.remember_export and not saved.restore
    monkeypatch.setattr("frameflow.ui.dialogs.pick_dialog.load_key", lambda: "test")
    pick = PickDialog(win._all, [], win)
    qtbot.addWidget(pick)
    assert pick.options == Options(DETAIL, .25, True)
    assert not pick.consent.isChecked() and not pick.start.isEnabled()
    pick.close()
    other = MainWindow(win.context)
    qtbot.addWidget(other)
    other.show()
    QApplication.processEvents()
    assert other._current_project is None and other.tokens.light
    assert other.filters[3][1].text() == "现场"
    assert other.current_preferences() == saved
    other.close()


def test_invalid_settings_revert_and_defaults_are_staged(studio, qtbot, tmp_path):
    settings = QSettings(str(tmp_path / "isolated.ini"), QSettings.Format.IniFormat)
    for name, value in (("ui/size", "bad"), ("ui/sort", 999), ("ui/accent", "#invalid"),
                        ("qwen/budget", "nan"), ("mapping/1", 9)):
        settings.setValue(name, value)
    assert Preferences.read(settings) == Preferences()
    starting = replace(studio.prefs, accent="#5E8B11", mapping=(4, 3, 1))
    dlg = SettingsDialog(studio, starting)
    qtbot.addWidget(dlg)
    dlg.reset.click()
    assert dlg.values().accent == DEFAULT_ACCENT and dlg.values().mapping == (5, 3, 1)
    dlg.cancel.click()
    assert studio.tokens.accent == starting.accent


def test_combo_keyboard_and_small_window(studio, qtbot):
    win = studio
    win.resize(990, 620)
    QApplication.processEvents()
    assert win.sort.width() >= win.sort.fontMetrics().horizontalAdvance(win.sort.currentText()) + 35
    assert win.sort.geometry().right() < win.switch.geometry().left()
    win.sort.setFocus()
    qtbot.keyClick(win.sort, Qt.Key.Key_Down)
    assert win.sort.currentIndex() == 1
    assert win.preferences_button.isVisible()
    assert win.view.itemDelegate().tokens == win.tokens


def test_export_and_grade_controls_fit_two_lines(studio, qtbot):
    from unittest.mock import Mock
    win = studio
    lr = Mock()
    lr.detect.return_value = []
    win.settings.setValue("export/ratings", "4,5")
    win.settings.setValue("export/remember", False)
    raw = [replace(p, file_name=f"sample-{i}.NEF", file_format="NEF", rating=3)
           for i, p in enumerate(win._all)]
    dialog = ExportDialog(win.context.exports, win._current_project, raw, win, lr, win.notes,
                          win.settings, win.context.paths.data_dir)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    assert dialog.ratings == {3, 4, 5}
    for field in [*dialog.levels, *win.picks.buttons.values()]:
        text = field.text().splitlines()
        assert len(text) == 2
        assert field.height() >= 2 * field.fontMetrics().height()
    dialog.close()


def test_scoring_uses_only_the_filtered_list(studio, qtbot):
    win = studio
    win.picks.buttons["好"].click()
    win.search.setText(win.model.photo_at(0).file_name)
    assert win.model.rowCount() == 1
    first = win.model.photo_at(0).id
    QTimer.singleShot(0, lambda: QApplication.activeModalWidget().apply.click())
    win.picks.rate.click()
    assert {p.id: p.rating for p in win._all if p.rating} == {first: 5}
    assert win.model.rowCount() == 1
    win.undo()
    assert not any(p.rating for p in win._all)
