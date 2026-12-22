from __future__ import annotations

from pathlib import Path

from frameflow.core.metadata.extractor import extract_metadata
from tests.helpers import make_jpeg


def test_metadata_without_exif_is_graceful(tmp_path: Path):
    path = make_jpeg(tmp_path / "plain.jpg", size=(640, 480))
    metadata = extract_metadata(path, "JPG")
    assert metadata.width == 640
    assert metadata.height == 480
    assert metadata.camera_model is None


def test_png_dimensions(tmp_path: Path):
    path = tmp_path / "plain.png"
    from PIL import Image

    Image.new("RGB", (320, 200), (20, 30, 40)).save(path)
    metadata = extract_metadata(path, "PNG")
    assert metadata.width == 320
    assert metadata.height == 200
