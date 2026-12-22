from __future__ import annotations

from pathlib import Path

from frameflow.core.models import PhotoRecord
from tests.helpers import make_jpeg, source_snapshot


def test_scan_real_files_and_errors(tmp_path: Path, make_service):
    paths, database, projects, photos, service = make_service
    root = tmp_path / "source"
    root.mkdir()
    make_jpeg(root / "a.jpg", size=(640, 480))
    make_jpeg(root / "b.jpg", size=(800, 600))
    (root / "broken.jpg").write_bytes(b"this is not a jpeg")
    (root / "ignore.txt").write_text("not a photo")
    before = source_snapshot(root)
    project = projects.create("Test", root, None, None)
    summary = service.scan(project.id, root, recursive=True)
    after = source_snapshot(root)

    assert summary.discovered == 3
    assert summary.indexed == 3
    assert summary.errors == 1
    assert before == after
    rows = photos.list_for_project(project.id)
    assert len(rows) == 3
    assert any(row.scan_status == "ERROR" for row in rows)
    assert {row.file_name for row in rows} == {"a.jpg", "b.jpg", "broken.jpg"}
    for row in rows:
        assert isinstance(row, PhotoRecord)
        assert Path(row.file_path).parent == root
    database.dispose()
    assert paths.db_path.exists()
    assert str(paths.data_dir) in str(paths.db_path)


def test_rescan_removes_stale_rows(tmp_path: Path, make_service):
    _paths, database, projects, photos, service = make_service
    root = tmp_path / "source"
    root.mkdir()
    keep = make_jpeg(root / "keep.jpg")
    remove = make_jpeg(root / "remove.jpg")
    project = projects.create("Test", root, None, None)
    service.scan(project.id, root, recursive=True)
    assert photos.count(project.id) == 2
    remove.unlink()
    service.scan(project.id, root, recursive=True)
    rows = photos.list_for_project(project.id)
    assert len(rows) == 1
    assert rows[0].file_name == "keep.jpg"
    database.dispose()
