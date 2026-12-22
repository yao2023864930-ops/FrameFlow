from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from frameflow.core.image.thumbnails import ThumbnailGenerator
from frameflow.core.metadata.exiftool import find_exiftool
from frameflow.core.metadata.extractor import extract_metadata
from frameflow.core.models import PhotoRecord
from frameflow.paths import AppPaths


pytestmark = pytest.mark.real_media
ARW = os.environ.get("FRAMEFLOW_ARW_SAMPLE", "")
CR3 = os.environ.get("FRAMEFLOW_CR3_SAMPLE", "")


def _thumb(tmp_path: Path, source: Path, file_format: str):
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    metadata = extract_metadata(source, file_format)
    paths = AppPaths.create(tmp_path / "data")
    photo = PhotoRecord(
        id=1,
        project_id="probe",
        file_path=str(source),
        relative_path=source.name,
        file_name=source.name,
        file_size=source.stat().st_size,
        file_format=file_format,
        file_mtime_ns=source.stat().st_mtime_ns,
    )
    relative = ThumbnailGenerator(paths).ensure("probe", photo)
    thumb = paths.cache_dir / relative
    assert thumb.exists() and thumb.stat().st_size > 0
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
    return metadata


@pytest.mark.skipif(not ARW or not Path(ARW).is_file(), reason="FRAMEFLOW_ARW_SAMPLE not set")
def test_real_sony_arw(tmp_path: Path):
    source = Path(ARW)
    metadata = _thumb(tmp_path, source, "ARW")
    assert metadata.width and metadata.width > 1000
    assert metadata.camera_model
    assert metadata.aperture is not None
    assert metadata.capture_time


@pytest.mark.skipif(not CR3 or not Path(CR3).is_file(), reason="FRAMEFLOW_CR3_SAMPLE not set")
@pytest.mark.skipif(find_exiftool() is None, reason="ExifTool not available for CR3 metadata")
def test_real_canon_cr3(tmp_path: Path):
    source = Path(CR3)
    metadata = _thumb(tmp_path, source, "CR3")
    assert metadata.width == 6000
    assert metadata.height == 4000
    assert "Canon" in (metadata.camera_model or "")
    assert metadata.lens_model
    assert metadata.iso == 100
    assert metadata.capture_time
