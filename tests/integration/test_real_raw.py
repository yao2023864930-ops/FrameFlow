from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
import rawpy

from frameflow.config import AppConfig
from frameflow.core.image.thumbnails import ThumbnailGenerator
from frameflow.core.scanner.service import ScanService
from frameflow.db.repository import PhotoRepository, ProjectRepository
from frameflow.db.session import Database
from frameflow.paths import AppPaths


pytestmark = pytest.mark.real_media
NEF = os.environ.get("FRAMEFLOW_NEF_SAMPLE", "")


@pytest.mark.skipif(not NEF or not Path(NEF).is_file(), reason="FRAMEFLOW_NEF_SAMPLE not set")
def test_real_nef_metadata_thumbnail_and_readonly(tmp_path: Path):
    original = Path(NEF)
    original_before = original.read_bytes()
    source = tmp_path / "sample.NEF"
    shutil.copy2(original, source)
    before = source.read_bytes()

    paths = AppPaths.create(tmp_path / "data")
    database = Database(paths.db_path)
    database.create_schema()
    projects = ProjectRepository(database)
    photos = PhotoRepository(database)
    project = projects.create("NEF", tmp_path, None, None)
    summary = ScanService(projects, photos, AppConfig()).scan(
        project.id, tmp_path, recursive=False
    )
    assert summary.errors == 0
    row = next(r for r in photos.list_for_project(project.id) if r.file_name == source.name)
    with rawpy.imread(str(original)) as raw:
        assert (row.width, row.height) == (raw.sizes.width, raw.sizes.height)
        assert row.width > 0 and row.height > 0
    assert "NIKON" in (row.camera_model or "").upper()
    relative = ThumbnailGenerator(paths).ensure(project.id, row)
    thumb = paths.cache_dir / relative
    assert thumb.exists() and thumb.stat().st_size > 0
    assert source.read_bytes() == before
    assert original.read_bytes() == original_before
    database.dispose()
