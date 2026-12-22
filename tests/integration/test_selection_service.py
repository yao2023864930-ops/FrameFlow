from __future__ import annotations

from pathlib import Path

from frameflow.core.selection.service import SelectionService
from frameflow.db.models import Photo
from frameflow.db.repository import PhotoRepository, ProjectRepository
from frameflow.db.session import Database
from tests.helpers import make_jpeg


def test_missing_file_with_human_selection_is_preserved(tmp_path: Path, make_service):
    _paths, database, projects, photos, service = make_service
    root = tmp_path / "source"
    keep = make_jpeg(root / "keep.jpg")
    gone = make_jpeg(root / "gone.jpg")
    project = projects.create("Missing", root, None, None)
    service.scan(project.id, root, recursive=True)
    rows = photos.list_for_project(project.id)
    gone_row = next(row for row in rows if row.file_name == "gone.jpg")
    SelectionService(database).set_status([gone_row.id], "SELECTED")
    gone.unlink()

    service.scan(project.id, root, recursive=True)
    rows = photos.list_for_project(project.id)
    missing = next(row for row in rows if row.file_name == "gone.jpg")
    assert missing.scan_status == "MISSING"
    assert missing.selection_status == "SELECTED"
    assert keep.exists()
    database.dispose()


def test_selection_persistence_undo_and_counts(tmp_path: Path, make_service):
    paths, database, projects, photos, service = make_service
    root = tmp_path / "source"
    for index in range(3):
        make_jpeg(root / f"{index}.jpg", color=(index * 40, 80, 120))
    project = projects.create("Selections", root, None, None)
    service.scan(project.id, root, recursive=True)
    rows = photos.list_for_project(project.id)
    ids = [row.id for row in rows]
    selections = SelectionService(database)

    assert selections.set_status(ids[:2], "SELECTED") == 2
    assert selections.set_rating([ids[0]], 5) == 1
    assert selections.set_favorite([ids[0]], True) == 1
    assert selections.set_color([ids[0]], "RED") == 1
    assert selections.set_status([ids[2]], "REJECTED") == 1

    counts = selections.counts(project.id)
    assert counts.total == 3
    assert counts.selected == 2
    assert counts.rejected == 1
    assert counts.favorites == 1
    assert counts.undecided == 0

    selected = photos.list_for_project(project.id, status="SELECTED")
    assert len(selected) == 2
    assert selected[0].rating in {0, 5}
    assert photos.list_for_project(project.id, favorite_only=True)[0].is_favorite
    assert photos.list_for_project(project.id, color_label="RED")[0].id == ids[0]
    assert len(photos.list_for_project(project.id, min_rating=5)) == 1
    assert len(photos.list_for_project(project.id, name_query="1")) == 1
    assert photos.list_for_project(project.id, sort="name_desc")[0].file_name == "2.jpg"
    with database.write_session() as session:
        session.get(Photo, ids[0]).capture_time = "2026-12-07 12:00:00"
    assert len(photos.list_for_project(project.id, since="2026-12-07 00:00:00")) == 1

    # A background rescan must not overwrite human state.
    service.scan(project.id, root, recursive=True)
    after_rescan = {row.id: row for row in photos.list_for_project(project.id)}
    assert after_rescan[ids[0]].selection_status == "SELECTED"
    assert after_rescan[ids[0]].rating == 5
    assert after_rescan[ids[1]].selection_status == "SELECTED"
    assert after_rescan[ids[2]].selection_status == "REJECTED"
    assert projects.get(project.id).selected_count == 2

    database.dispose()
    reopened = Database(paths.db_path)
    reopened.create_schema()
    reopened_photos = PhotoRepository(reopened)
    reopened_selection = SelectionService(reopened)
    persisted = reopened_photos.list_for_project(project.id)
    assert {row.selection_status for row in persisted} == {"SELECTED", "REJECTED"}
    assert reopened_selection.counts(project.id).selected == 2
    assert reopened_selection.undo_last() == 1
    assert reopened_selection.counts(project.id).rejected == 0
    reopened.dispose()
