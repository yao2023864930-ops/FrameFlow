from pathlib import Path
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMessageBox

from frameflow.core.export.handoffs import Handoffs
from frameflow.core.export.service import ExportError, ExportService
from frameflow.core.integrations.lightroom import LightroomInstallation
from frameflow.core.models import ProjectRecord
from frameflow.ui.dialogs.export_dialog import EXPORT, EXPORT_AND_LR, TEMP_LR, ExportDialog
from frameflow.ui.dialogs.handoff_dialog import HandoffDialog
from tests.integration.test_raw_culling import sample


def setup_dialog(qtbot, tmp_path):
    source = tmp_path / "card"
    project = ProjectRecord("a", "test", str(source), None, None)
    rows = [sample(source, "A/photo.NEF", 4), sample(source, "B/photo.NEF", 5),
            sample(source, "C/excluded.NEF", 1)]
    lr = Mock()
    lr.detect.return_value = [LightroomInstallation("cloud", "LR", tmp_path / "LR")]
    data = tmp_path / "data"
    data.mkdir()
    settings = QSettings(str(data / "config.ini"), QSettings.Format.IniFormat)
    settings.setValue("export/embed", True)
    dialog = ExportDialog(ExportService(), project, rows, None, lr, settings=settings, data_dir=data)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.minimum(4)
    return dialog, lr


def run(qtbot, dialog):
    assert dialog.start.isEnabled()
    dialog.start.click()
    qtbot.waitUntil(lambda: dialog.task is None, timeout=10000)
    assert dialog.last_summary is not None, dialog.status.text()


@pytest.mark.parametrize("mode", [EXPORT, EXPORT_AND_LR, TEMP_LR])
def test_workflows(qtbot, tmp_path, mode):
    d, lr = setup_dialog(qtbot, tmp_path)
    d.modes.button(mode).click()
    assert d.target.isHidden() == (mode == TEMP_LR)
    assert d.lr.isHidden() == (mode == EXPORT)
    if mode != TEMP_LR:
        assert not d.start.isEnabled()
        d.target.setText(str(tmp_path))
    assert d.embed.isChecked() == (mode != EXPORT)
    assert d.embed.isHidden() == (mode == EXPORT)
    run(qtbot, d)
    assert d.copied == 2
    for item in d.plan.items:
        raw = item.source.read_bytes()
        assert b"Rating>0<" in raw
        if mode != EXPORT:
            raw = raw.replace(b"Rating>0<", f"Rating>{item.rating}<".encode())
        assert item.target.read_bytes() == raw
    assert not list(tmp_path.rglob("*.xmp"))
    if mode == EXPORT:
        lr.open_paths.assert_not_called()
    else:
        lr.open_paths.assert_called_once_with([d.plan.target_dir], d.lr.currentData())
    if mode == TEMP_LR:
        assert d.settings.value("export/parent") is None
        assert len(list(d.plan.target_dir.iterdir())) == 2
        d.batches.verify(d.plan.target_dir)
    else:
        assert d.batches.batches() == []


def test_changed_or_unregistered_folder_cannot_be_cleaned(qtbot, tmp_path):
    d, _ = setup_dialog(qtbot, tmp_path)
    d.modes.button(TEMP_LR).click()
    run(qtbot, d)
    batches = Handoffs(tmp_path / "data")
    folder, = batches.batches()
    batches.verify(folder)
    with pytest.raises(ExportError):
        batches.verify(tmp_path / "card")
    other = batches.new_folder()
    other.mkdir()
    with pytest.raises(ExportError):
        batches.verify(other)
    extra = folder / "photo.xmp"
    extra.write_text("edits")
    with pytest.raises(ExportError):
        batches.verify(folder)
    extra.unlink()
    item = d.plan.items[0]
    item.target.write_bytes(b"changed")
    with pytest.raises(ExportError):
        batches.verify(folder)
    assert item.target.exists() and item.source.exists()


def test_keep_is_default_and_cleanup_requires_confirmation(qtbot, tmp_path, monkeypatch):
    d, _ = setup_dialog(qtbot, tmp_path)
    d.modes.button(TEMP_LR).click()
    run(qtbot, d)
    manager = HandoffDialog(d.batches, d)
    qtbot.addWidget(manager)
    assert manager.listing.count() == 1
    monkeypatch.setattr(QMessageBox, "exec", lambda box: box.defaultButton().click())
    manager.recycle()
    assert manager.task is None and d.plan.target_dir.exists()
    assert manager.selected_folders() == [d.plan.target_dir]


def test_incomplete_batch_never_opens_lightroom(qtbot, tmp_path):
    d, lr = setup_dialog(qtbot, tmp_path)
    d.modes.button(TEMP_LR).click()
    Path(d.photos[0].file_path).unlink()
    run(qtbot, d)
    assert d.copied == 1 and d.last_summary.failed == 1
    lr.open_paths.assert_not_called()
    d.batches.verify(d.plan.target_dir)


def test_switching_back_to_export_preserves_bytes(qtbot, tmp_path):
    d, lr = setup_dialog(qtbot, tmp_path)
    d.modes.button(TEMP_LR).click()
    assert d.embed.isChecked()
    d.modes.button(EXPORT_AND_LR).click()
    assert d.embed.isChecked()
    d.modes.button(EXPORT).click()
    assert not d.embed.isChecked() and d.embed.isHidden()
    d.target.setText(str(tmp_path))
    run(qtbot, d)
    assert all(i.target.read_bytes() == i.source.read_bytes() for i in d.plan.items)
    lr.open_paths.assert_not_called()


def test_recycle_only_confirmed_batch(qtbot, tmp_path, monkeypatch):
    d, _ = setup_dialog(qtbot, tmp_path)
    d.modes.button(TEMP_LR).click()
    run(qtbot, d)
    manager = HandoffDialog(d.batches, d)
    qtbot.addWidget(manager)
    trash = tmp_path / "mock-trash"
    qtfile = Mock()
    qtfile.supportsMoveToTrash.return_value = True
    qtfile.moveToTrash.side_effect = lambda name: bool(Path(name).rename(trash))
    monkeypatch.setattr("frameflow.ui.dialogs.handoff_dialog.QFile", qtfile)

    def confirm(box):
        next(b for b in box.buttons() if box.buttonRole(b) == QMessageBox.ButtonRole.DestructiveRole).click()

    monkeypatch.setattr(QMessageBox, "exec", confirm)
    manager.recycle()
    qtbot.waitUntil(lambda: manager.task is None)
    qtfile.moveToTrash.assert_called_once_with(str(d.plan.target_dir))
    assert manager.listing.count() == 0
    assert len(list(trash.iterdir())) == 2
    assert all(item.source.exists() for item in d.plan.items)


def test_reopen_does_not_export_twice(qtbot, tmp_path):
    d, lr = setup_dialog(qtbot, tmp_path)
    d.modes.button(TEMP_LR).click()
    run(qtbot, d)
    batch = d.plan.target_dir
    d.reopen.click()
    assert lr.open_paths.call_count == 2
    manager = HandoffDialog(d.batches, d, lr, batch)
    qtbot.addWidget(manager)
    assert "2 张 RAW" in manager.info.text()
    manager.reopen.click()
    lr.open_paths.assert_called_with([batch])
    assert lr.open_paths.call_count == 3 and d.batches.batches() == [batch]
    d.plan.items[0].target.unlink()
    manager.reopen.click()
    d.reopen.click()
    assert lr.open_paths.call_count == 3


@pytest.mark.parametrize("corrupt", [False, True])
def test_multibatch_selection_and_preflight(qtbot, tmp_path, monkeypatch, corrupt):
    from PySide6.QtCore import Qt
    import shutil

    d, lr = setup_dialog(qtbot, tmp_path)
    d.modes.button(TEMP_LR).click()
    run(qtbot, d)
    for _ in range(2):
        folder = d.batches.new_folder()
        shutil.copytree(d.plan.target_dir, folder)
        shutil.copyfile(d.plan.target_dir.with_suffix(".json"), folder.with_suffix(".json"))
    manager = HandoffDialog(d.batches, d, lr)
    qtbot.addWidget(manager)
    manager.show()
    assert not manager.clean.isEnabled()
    manager.all_batches.click()
    assert len(manager.selected_folders()) == 3
    manager.all_batches.click()
    assert not manager.selected_folders()
    for i in (0, 2):
        item = manager.listing.item(i)
        qtbot.mouseClick(manager.listing.viewport(), Qt.MouseButton.LeftButton,
                         pos=manager.listing.visualItemRect(item).center())
    selected = manager.selected_folders()
    assert len(selected) == 2 and "4 张 RAW" in manager.info.text()
    assert manager.clean.isEnabled() and not manager.reopen.isEnabled() and not manager.open.isEnabled()
    protected, = set(d.batches.batches()) - set(selected)
    trash = tmp_path / "trash"
    trash.mkdir()
    qtfile = Mock()
    qtfile.supportsMoveToTrash.return_value = True
    qtfile.moveToTrash.side_effect = lambda name: bool(Path(name).rename(trash / Path(name).name))
    monkeypatch.setattr("frameflow.ui.dialogs.handoff_dialog.QFile", qtfile)

    def confirm(box):
        assert "2 批共 4 张" in box.text()
        assert protected.name not in box.informativeText()
        if corrupt:
            next(selected[-1].glob("*.NEF")).write_bytes(b"changed")
        next(b for b in box.buttons() if box.buttonRole(b) == QMessageBox.ButtonRole.DestructiveRole).click()

    monkeypatch.setattr(QMessageBox, "exec", confirm)
    manager.clean.click()
    qtbot.waitUntil(lambda: manager.task is None)
    if corrupt:
        qtfile.moveToTrash.assert_not_called()
        assert manager.listing.count() == 3
    else:
        assert qtfile.moveToTrash.call_count == 2 and d.batches.batches() == [protected]
        assert not manager.selected_folders()
    d.batches.verify(protected)


def test_legacy_batches_stay_in_place(qtbot, tmp_path, monkeypatch):
    d, lr = setup_dialog(qtbot, tmp_path)
    d.modes.button(TEMP_LR).click()
    run(qtbot, d)
    local = tmp_path / "AppData" / "Local"
    local.mkdir(parents=True)
    legacy = local / "FrameFlow"
    legacy.mkdir()
    old = legacy / "Lightroom"
    d.batches.root.rename(old)
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    batches = Handoffs(legacy)
    assert batches.new_folder().parent == tmp_path / "FrameFlow" / "Lightroom"
    folder, = batches.batches()
    assert folder.parent == old and batches.contains(folder) and batches.contains(batches.root)
    manager = HandoffDialog(batches, d, lr)
    qtbot.addWidget(manager)
    manager.reopen.click()
    lr.open_paths.assert_called_with([folder])
    assert folder.exists() and not batches.root.exists()


def test_cleanup_preserves_edits_and_refuses_unrelated_files(qtbot, tmp_path, monkeypatch):
    d, lr = setup_dialog(qtbot, tmp_path)
    d.modes.button(TEMP_LR).click()
    run(qtbot, d)
    batch = d.plan.target_dir
    edits = [d.plan.items[0].target.with_suffix(ext) for ext in [".xmp", ".acr"]]
    for edit in edits:
        edit.write_bytes(b"saved edits")
    trash = tmp_path / "trash"
    trash.mkdir()
    qtfile = Mock()
    qtfile.supportsMoveToTrash.return_value = True
    qtfile.moveToTrash.side_effect = lambda name: bool(Path(name).rename(trash / Path(name).name))
    monkeypatch.setattr("frameflow.ui.dialogs.handoff_dialog.QFile", qtfile)
    manager = HandoffDialog(d.batches, d, lr)
    qtbot.addWidget(manager)
    for name in ("output.jpg", "other.xmp"):
        (batch / name).write_bytes(b"other")
        manager.recycle()
        qtfile.moveToTrash.assert_not_called()
        (batch / name).unlink()

    def confirm(box):
        assert "保留 2 个编辑记录" in box.informativeText()
        next(b for b in box.buttons() if box.buttonRole(b) == QMessageBox.ButtonRole.DestructiveRole).click()

    monkeypatch.setattr(QMessageBox, "exec", confirm)
    manager.recycle()
    qtbot.waitUntil(lambda: manager.task is None)
    assert qtfile.moveToTrash.call_count == 2
    assert all(edit.read_bytes() == b"saved edits" for edit in edits)
    assert all(item.source.exists() for item in d.plan.items)
    assert not d.batches.batches()
