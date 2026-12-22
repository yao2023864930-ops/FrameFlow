from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from frameflow.core.export.service import (
    ExportConflictError,
    ExportError,
    ExportService,
)
from frameflow.core.selection.service import SelectionService
from tests.helpers import make_jpeg, source_snapshot


def _setup_selection(tmp_path: Path, make_service):
    paths, database, projects, photos, scan_service = make_service
    root = tmp_path / "source"
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        make_jpeg(root / name, size=(320, 240), color=(hash(name) % 255, 80, 120))
    project = projects.create("Export", root, None, None)
    scan_service.scan(project.id, root, recursive=True)
    rows = photos.list_for_project(project.id)
    selections = SelectionService(database)
    selections.set_status([rows[0].id, rows[1].id], "SELECTED")
    selections.set_status([rows[2].id], "REJECTED")
    rows = photos.list_for_project(project.id)
    return paths, database, project, rows, root


def test_export_only_selected_and_verify(tmp_path: Path, make_service):
    _paths, database, project, rows, root = _setup_selection(tmp_path, make_service)
    before = source_snapshot(root)
    target = tmp_path / "export"
    service = ExportService()
    plan = service.build_plan(project, rows, target, strategy="skip")
    assert plan.selected_count == 2
    summary = service.execute(plan)
    assert summary.copied == 2
    assert summary.failed == 0
    assert summary.skipped == 0
    for item in plan.items:
        assert item.target.exists()
        assert item.target.read_bytes() == item.source.read_bytes()
        assert item.target.stat().st_size == item.source.stat().st_size
    assert source_snapshot(root) == before
    database.dispose()


def test_export_conflict_skip_and_rename(tmp_path: Path, make_service):
    _paths, database, project, rows, root = _setup_selection(tmp_path, make_service)
    target = tmp_path / "export"
    selected = [row for row in rows if row.selection_status == "SELECTED"]
    target.mkdir()
    first = selected[0]
    existing = target / first.relative_path
    existing.parent.mkdir(parents=True, exist_ok=True)
    existing.write_bytes(b"do not overwrite")
    service = ExportService()

    skip_plan = service.build_plan(project, rows, target, strategy="skip")
    skip_summary = service.execute(skip_plan)
    assert skip_summary.skipped >= 1
    assert existing.read_bytes() == b"do not overwrite"

    rename_plan = service.build_plan(project, rows, target, strategy="rename")
    rename_summary = service.execute(rename_plan)
    assert rename_summary.copied >= 1
    assert existing.read_bytes() == b"do not overwrite"
    assert any("(1)" in item.target.name for item in rename_plan.items if item.photo_id == first.id)
    database.dispose()


def test_export_conflict_cancel_and_source_target_guard(tmp_path: Path, make_service):
    _paths, database, project, rows, root = _setup_selection(tmp_path, make_service)
    target = tmp_path / "export"
    selected = [row for row in rows if row.selection_status == "SELECTED"]
    target.mkdir()
    existing = target / selected[0].relative_path
    existing.parent.mkdir(parents=True, exist_ok=True)
    existing.write_bytes(b"existing")
    service = ExportService()
    with pytest.raises(ExportConflictError):
        service.build_plan(project, rows, target, strategy="cancel")
    with pytest.raises(ExportError):
        service.build_plan(project, rows, root / "inside", strategy="skip")
    database.dispose()


def test_export_missing_source_fails_without_partial_target(tmp_path: Path, make_service):
    _paths, database, project, rows, root = _setup_selection(tmp_path, make_service)
    selected = [row for row in rows if row.selection_status == "SELECTED"]
    Path(selected[0].file_path).unlink()
    target = tmp_path / "export"
    service = ExportService()
    plan = service.build_plan(project, rows, target, strategy="skip")
    summary = service.execute(plan)
    assert summary.failed == 1
    assert not (target / selected[0].relative_path).exists()
    database.dispose()
