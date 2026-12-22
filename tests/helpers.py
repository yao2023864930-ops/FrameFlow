from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image


def make_jpeg(path: Path, size: tuple[int, int] = (1200, 800), color=(80, 120, 160)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size, color)
    image.save(path, "JPEG", quality=90)
    return path


def make_pattern_jpeg(
    path: Path,
    size: tuple[int, int] = (640, 480),
    offset: int = 0,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size)
    pixels = image.load()
    for y in range(size[1]):
        for x in range(size[0]):
            pixels[x, y] = (
                (x * 3 + offset) % 255,
                (y * 5 + offset * 2) % 255,
                ((x + y) * 2 + offset * 3) % 255,
            )
    image.save(path, "JPEG", quality=92)
    return path


def source_snapshot(root: Path) -> dict[str, tuple[int, str]]:
    snapshot: dict[str, tuple[int, str]] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        snapshot[path.relative_to(root).as_posix()] = (path.stat().st_size, digest)
    return snapshot
