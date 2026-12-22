from __future__ import annotations

from pathlib import Path

from frameflow.config import AppConfig
from frameflow.core.models import PhotoRecord
from frameflow.db.repository import PhotoRepository, ProjectRepository
from frameflow.db.session import Database
from frameflow.paths import AppPaths


def test_project_and_photo_persist_across_reopen(tmp_path: Path):
    paths = AppPaths.create(tmp_path / "data")
    database = Database(paths.db_path)
    database.create_schema()
    projects = ProjectRepository(database)
    photos = PhotoRepository(database)
    project = projects.create("Test", tmp_path / "source", None, None)
    records = [
        PhotoRecord(
            id=0,
            project_id=project.id,
            file_path=str(tmp_path / "source" / "a.jpg"),
            relative_path="a.jpg",
            file_name="a.jpg",
            file_size=12,
            file_format="JPG",
        )
    ]
    saved = photos.upsert_many(project.id, records, 1)
    assert saved[0].id > 0
    database.dispose()

    reopened = Database(paths.db_path)
    reopened.create_schema()
    project_again = ProjectRepository(reopened).get(project.id)
    assert project_again is not None
    rows = PhotoRepository(reopened).list_for_project(project.id)
    assert len(rows) == 1
    assert rows[0].file_name == "a.jpg"
    reopened.dispose()
