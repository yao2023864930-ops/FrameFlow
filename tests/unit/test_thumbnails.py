from __future__ import annotations

from pathlib import Path

from PIL import Image

from frameflow.core.image.thumbnails import ThumbnailGenerator
from frameflow.core.models import PhotoRecord
from frameflow.paths import AppPaths
from tests.helpers import make_jpeg


def test_thumbnail_generation_is_bounded_and_keeps_source(tmp_path: Path):
    paths = AppPaths.create(tmp_path / "data")
    source = make_jpeg(tmp_path / "source" / "photo.jpg", size=(1800, 1200))
    before = source.read_bytes()
    project_id = "project-test"
    photo = PhotoRecord(
        id=1,
        project_id=project_id,
        file_path=str(source),
        relative_path="photo.jpg",
        file_name="photo.jpg",
        file_size=source.stat().st_size,
        file_format="JPG",
        file_mtime_ns=source.stat().st_mtime_ns,
    )
    generator = ThumbnailGenerator(paths, size=480, quality=85)
    relative = generator.ensure(project_id, photo)
    target = paths.cache_dir / relative
    assert target.exists()
    with Image.open(target) as image:
        assert max(image.size) <= 480
        assert image.mode == "RGB"
    assert source.read_bytes() == before

def test_concurrent_thumbnail_requests_share_one_render(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    paths = AppPaths.create(tmp_path / "data")
    source = make_jpeg(tmp_path / "images" / "photo.jpg", size=(1200, 800))
    photo = PhotoRecord(id=1, project_id="p", file_path=str(source), relative_path=source.name,
                        file_name=source.name, file_size=source.stat().st_size, file_format="JPG")
    generator = ThumbnailGenerator(paths)
    renders = []
    render = generator._render

    def track(*args):
        renders.append(1)
        render(*args)

    monkeypatch.setattr(generator, "_render", track)
    with ThreadPoolExecutor(max_workers=8) as pool:
        files = list(pool.map(lambda _: generator.ensure("p", photo), range(16)))
    assert len(renders) == 1
    assert len(set(files)) == 1
    assert not list(paths.cache_dir.rglob("*.tmp"))
    with Image.open(paths.cache_dir / files[0]) as result:
        result.verify()
