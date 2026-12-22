from __future__ import annotations

from pathlib import Path

import pytest

from frameflow.config import AppConfig
from frameflow.core.scanner.service import ScanService
from frameflow.db.repository import PhotoRepository, ProjectRepository
from frameflow.db.session import Database
from frameflow.paths import AppPaths


@pytest.fixture()
def make_service(tmp_path: Path):
    paths = AppPaths.create(tmp_path / "data")
    database = Database(paths.db_path)
    database.create_schema()
    projects = ProjectRepository(database)
    photos = PhotoRepository(database)
    service = ScanService(projects, photos, AppConfig())
    yield paths, database, projects, photos, service
    database.dispose()
