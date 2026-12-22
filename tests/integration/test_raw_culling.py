import os
import struct
import threading
from pathlib import Path

import pytest

from frameflow.core.export.service import ExportError, ExportService
from frameflow.core.models import PhotoRecord, ProjectRecord
from frameflow.core.selection.service import SelectionService
from tests.helpers import make_jpeg


def test_card_identity_and_project_undo(tmp_path, make_service):
    _, db, projects, photos, scanner = make_service
    selections = SelectionService(db)
    root = tmp_path / "DCIM"
    make_jpeg(root / "same.jpg")
    a = projects.create("A", root, "card-a", "DCIM")
    assert projects.find_by_location(root, "card-b", "DCIM") is None
    b = projects.create("B", root, "card-b", "DCIM")
    assert projects.find_by_location(root, "card-a", "DCIM").id == a.id
    for p in (a, b):
        scanner.scan(p.id, root, False)
        selections.set_rating([photos.list_for_project(p.id)[0].id], 4)
    assert selections.undo_last(a.id, ratings_only=True) == 1
    assert photos.list_for_project(a.id)[0].rating == 0
    assert photos.list_for_project(b.id)[0].rating == 4


def test_replaced_photo_does_not_inherit_rating(tmp_path, make_service):
    _, db, projects, photos, scanner = make_service
    root = tmp_path / "DCIM"
    path = make_jpeg(root / "same.jpg")
    p = projects.create("A", root, None, None)
    scanner.scan(p.id, root, False)
    old = photos.list_for_project(p.id)[0]
    SelectionService(db).set_rating([old.id], 5)
    data = bytearray(path.read_bytes())
    data[-4] ^= 1
    path.write_bytes(data)
    os.utime(path, ns=(old.file_mtime_ns, old.file_mtime_ns))
    scanner.scan(p.id, root, False)
    new, = photos.list_for_project(p.id)
    assert new.id != old.id and new.rating == 0
    assert photos.get(old.id).rating == 5
    assert photos.count(p.id) == 1


def test_cancel_during_discovery_preserves_index(tmp_path, make_service):
    _, _, projects, photos, scanner = make_service
    root = tmp_path / "DCIM"
    make_jpeg(root / "test.jpg")
    p = projects.create("A", root, None, None)
    scanner.scan(p.id, root, False)
    stop = threading.Event()
    stop.set()
    assert scanner.scan(p.id, root, False, stop).cancelled
    assert photos.list_for_project(p.id)[0].scan_status == "INDEXED"


def sample(root, name, rating, valid=True):
    packet = b'<x:xmpmeta xmlns:xmp="http://ns.adobe.com/xap/1.0/"><xmp:Rating>0</xmp:Rating></x:xmpmeta>'
    header = struct.pack("<2sHIHHHIII", b"II", 42, 8, 1, 700, 1, len(packet), 26, 0)
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + packet + b"data" if valid else b"not a TIFF")
    stat = path.stat()
    return PhotoRecord(id=rating, project_id="a", file_path=str(path), file_name=path.name,
                       relative_path=name, file_size=stat.st_size, file_mtime_ns=stat.st_mtime_ns,
                       file_format=path.suffix[1:].upper(), rating=rating, scan_status="INDEXED")


def test_rated_raw_export_no_sidecar(tmp_path):
    root = tmp_path / "DCIM"
    project = ProjectRecord("a", "test", str(root), None, None)
    photos = [sample(root, f"file{i}.NEF", i) for i in range(6)]
    photos.append(sample(root, "file5.jpg", 5))
    service = ExportService()
    plan = service.build_plan(project, photos, tmp_path/"batch", ratings={1, 3, 5}, embed=True, fresh=True)
    assert service.execute(plan).copied == 3
    assert len(list(plan.target_dir.iterdir())) == 3
    for item in plan.items:
        src = item.source.read_bytes()
        assert b"Rating>0<" in src
        assert item.target.read_bytes() == src.replace(b"Rating>0<", f"Rating>{item.rating}<".encode())
    plan = service.build_plan(project, photos, tmp_path/"all", ratings=set(range(6)), fresh=True)
    assert service.execute(plan).copied == 6
    assert all(item.source.read_bytes() == item.target.read_bytes() for item in plan.items)
    assert not list(tmp_path.rglob("*.xmp"))


def test_unsupported_embedding_and_retry(tmp_path):
    root = tmp_path / "DCIM"
    project = ProjectRecord("a", "test", str(root), None, None)
    p = sample(root, "test.NEF", 4, valid=False)
    service = ExportService()
    plan = service.build_plan(project, [p], tmp_path/"batch", ratings={4}, embed=True)
    result = service.execute(plan)
    assert result.failed == 1 and not list(plan.target_dir.iterdir())
    result.failed_items[0].target = root / "danger.NEF"
    assert service.retry_failed(result.failed_items,"skip").failed == 1
    assert not (root/"danger.NEF").exists()


def test_parent_target_cannot_loop_into_source(tmp_path):
    root = tmp_path / "DCIM"
    project = ProjectRecord("a", "test", str(root), None, None)
    p = sample(root, "DCIM/sub/test.NEF", 4)
    with pytest.raises(ExportError):
        ExportService().build_plan(project, [p], tmp_path, ratings={4})
