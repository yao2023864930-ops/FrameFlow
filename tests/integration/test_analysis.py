from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageFilter

from frameflow.core.analysis.hashing import dhash, hamming_distance, load_gray, phash, sharpness
from frameflow.core.analysis.service import AnalysisService
from frameflow.core.analysis.grouping import GroupService
from frameflow.core.image.thumbnails import ThumbnailGenerator
from frameflow.db.repository import PhotoRepository, ProjectRepository
from frameflow.db.models import PhotoGroup, PhotoGroupMember
from frameflow.db.session import Database
from frameflow.paths import AppPaths
from tests.helpers import make_jpeg


def _pattern(path: Path, blur: bool = False, offset: int = 0) -> None:
    image = Image.new("RGB", (640, 480))
    pixels = image.load()
    for y in range(480):
        for x in range(640):
            pixels[x, y] = (
                (x * 3 + offset) % 255,
                (y * 5 + offset * 2) % 255,
                ((x + y) * 2 + offset * 3) % 255,
            )
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(8))
    image.save(path, "JPEG", quality=92)


def test_hash_stability_and_sharpness(tmp_path: Path):
    path = tmp_path / "sharp.jpg"
    _pattern(path)
    copy = tmp_path / "copy.jpg"
    Image.open(path).save(copy, "JPEG", quality=90)
    gray_a = load_gray(path)
    gray_b = load_gray(copy)
    assert dhash(gray_a) == dhash(gray_b)
    assert hamming_distance(phash(gray_a), phash(gray_b)) <= 2
    blurred_path = tmp_path / "blurred.jpg"
    Image.open(path).filter(ImageFilter.GaussianBlur(5)).save(blurred_path, "JPEG")
    assert sharpness(gray_a) > sharpness(load_gray(blurred_path))


def test_analysis_service_creates_metrics_and_duplicate_group(tmp_path: Path):
    paths = AppPaths.create(tmp_path / "data")
    db = Database(paths.db_path)
    db.create_schema()
    projects = ProjectRepository(db)
    photos = PhotoRepository(db)
    root = tmp_path / "photos"
    root.mkdir()
    source = tmp_path / "photos" / "a.jpg"
    _pattern(source)
    Image.open(source).save(root / "a_copy.jpg", "JPEG", quality=90)
    _pattern(root / "other.jpg", offset=80)
    project = projects.create("M4", root, None, None)
    from frameflow.core.scanner.service import ScanService
    from frameflow.config import AppConfig

    ScanService(projects, photos, AppConfig()).scan(project.id, root, True)
    generator = ThumbnailGenerator(paths, size=512)
    groups = GroupService(db)
    service = AnalysisService(db, photos, groups, generator)
    summary = service.analyze_project(project.id)
    assert summary.analyzed == 3
    assert summary.errors == 0
    assert summary.groups >= 1
    rows = photos.list_for_project(project.id)
    assert all(row.sharpness is not None and row.phash for row in rows)
    found = [group for group in groups.list_groups(project.id) if group.group_type == "DUPLICATE"]
    assert found
    assert {member.file_name for member in found[0].members} == {"a.jpg", "a_copy.jpg"}

    other = next(row for row in rows if row.file_name == "other.jpg")
    with db.write_session() as session:
        extra = PhotoGroup(
            project_id=project.id,
            group_type="SIMILAR",
            group_name="手动组",
            similarity_score=0.0,
            user_modified=1,
        )
        session.add(extra)
        session.flush()
        session.add(PhotoGroupMember(group_id=extra.id, photo_id=other.id, similarity_score=0.0))
        extra_id = extra.id

    merged_id = groups.merge_groups([found[0].id, extra_id])
    assert merged_id is not None
    merged = next(group for group in groups.list_groups(project.id) if group.id == merged_id)
    assert merged.group_type == "MIXED"
    assert len(merged.members) == 3

    split_id = groups.split_group(merged_id, [merged.members[0].photo_id])
    assert split_id is not None
    assert any(group.id == split_id and len(group.members) == 1 for group in groups.list_groups(project.id))
    assert groups.remove_members(split_id, [merged.members[0].photo_id]) == 1
    db.dispose()
