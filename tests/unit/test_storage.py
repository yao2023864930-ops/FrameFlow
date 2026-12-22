from __future__ import annotations

from pathlib import Path

import pytest

from frameflow.core.storage.source import SourceReader


def test_reader_filters_and_never_writes(tmp_path: Path):
    root = tmp_path / "source"
    root.mkdir()
    (root / "a.JPG").write_bytes(b"jpeg")
    (root / "b.NEF").write_bytes(b"raw")
    (root / "notes.txt").write_text("ignore me")
    nested = root / "nested"
    nested.mkdir()
    (nested / "c.png").write_bytes(b"png")

    reader = SourceReader(root)
    files = list(reader.iter_files(frozenset({".jpg", ".nef", ".png"})))
    names = {file.relative_path for file in files}
    assert names == {"a.JPG", "b.NEF", "nested/c.png"}
    assert not (root / ".frameflow").exists()


def test_reader_rejects_path_traversal(tmp_path: Path):
    root = tmp_path / "source"
    root.mkdir()
    reader = SourceReader(root)
    with pytest.raises(ValueError):
        reader.read_bytes("../outside.txt")


def test_reader_reads_bytes_read_only(tmp_path: Path):
    root = tmp_path / "source"
    root.mkdir()
    path = root / "x.jpg"
    path.write_bytes(b"abc")
    reader = SourceReader(root)
    assert reader.read_bytes("x.jpg") == b"abc"
    assert path.read_bytes() == b"abc"
