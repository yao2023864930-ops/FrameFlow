"""Offline exposure measurements and candidate groups. No inference or network."""
from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image

from frameflow.ai.qwen import Preview
from frameflow.core.analysis.hashing import area_gray, dhash, hamming_distance, phash, sharpness
from frameflow.core.image.thumbnails import ThumbnailGenerator, thumbnail_absolute_path
from frameflow.core.models import PhotoRecord
from frameflow.core.storage.source import fingerprint
from frameflow.config import RAW_EXTENSIONS


@dataclass
class Frame:
    photo: PhotoRecord
    stamp: float | None
    ph: str
    dh: str
    landscape: bool
    colors: np.ndarray
    hint: str
    digest: str


def checked_path(root: Path, photo: PhotoRecord) -> Path:
    path = root / photo.relative_path
    if (not path.is_relative_to(root) or path.resolve() != path or path != Path(photo.file_path)
            or not path.is_file()):
        raise ValueError("照片路径变化")
    stat = path.stat()
    if (stat.st_size != photo.file_size or stat.st_mtime_ns != photo.file_mtime_ns
            or not photo.file_hash or fingerprint(path) != photo.file_hash):
        raise ValueError("文件内容变化，请重新扫描")
    return path


def measure(photo: PhotoRecord, thumb: ThumbnailGenerator, root: Path) -> Frame:
    checked_path(root, photo)
    path = thumbnail_absolute_path(thumb.paths, thumb.ensure(photo.project_id, photo))
    with Image.open(path) as im:
        rgb = np.asarray(im.convert("RGB"))
    # Use fixed-point BT.601 luma to preserve the rounding of existing previews.
    r, g, b = rgb.astype(np.uint32).transpose(2, 0, 1)
    gray = ((9798 * r + 19235 * g + 3735 * b + 16384) >> 15).astype(np.uint8)
    small = area_gray(gray, 256, 256)
    bins = (r >> 6) * 16 + (g >> 6) * 4 + (b >> 6)
    hist = np.bincount(bins.ravel(), minlength=64).astype(np.float32)
    hist *= np.float32(1 / bins.size)
    hint = (f"锐度{sharpness(small):.0f} 暗部{np.mean(gray < 8):.1%} "
            f"高光{np.mean(gray > 247):.1%}")
    try:
        stamp = (datetime.fromisoformat(photo.capture_time or "") - datetime(1970, 1, 1)).total_seconds()
    except (TypeError, ValueError):
        stamp = None
    return Frame(photo, stamp, phash(small), dhash(small), gray.shape[1] >= gray.shape[0],
                 hist, hint, hashlib.sha256(rgb.tobytes()).hexdigest())


def preview(frame: Frame, generator: ThumbnailGenerator, root: Path) -> Preview:
    path = checked_path(root, frame.photo)
    raw = path.suffix.lower() in RAW_EXTENSIONS
    with (generator._raw_image(path) if raw else generator._regular_image(path)) as original:
        image = original.convert("RGB")
        image.thumbnail((generator.size, generator.size), Image.Resampling.LANCZOS)
        image.info.clear()
        buf = io.BytesIO()
        image.save(buf, "JPEG", quality=86)
        width, height = image.size
        image.close()
    checked_path(root, frame.photo)
    return Preview(buf.getvalue(), frame.hint, width, height)


def _score(anchor: Frame, last: Frame, new: Frame) -> int | None:
    if anchor.landscape != new.landscape or anchor.photo.camera_model != new.photo.camera_model:
        return None
    if anchor.photo.focal_length and new.photo.focal_length:
        ratio = anchor.photo.focal_length / new.photo.focal_length
        if not 0.78 <= ratio <= 1.28:
            return None
    # Compare with the first frame as well as the preceding frame to avoid gradual drift.
    ph = hamming_distance(anchor.ph, new.ph)
    dh = hamming_distance(anchor.dh, new.dh)
    recent = last.stamp is not None and new.stamp is not None and abs(last.stamp - new.stamp) <= 3
    if ph > (26 if recent else 14) or dh > (25 if recent else 15):
        return None
    overlap = float(np.minimum(anchor.colors, new.colors).sum())
    if overlap < (0.60 if recent else 0.76):
        return None
    return ph + dh + (0 if recent else 10)


def candidates(frames: list[Frame]) -> list[list[Frame]]:
    groups: list[list[Frame]] = []
    for frame in sorted(frames, key=lambda f: (f.stamp or 0, f.photo.file_name, f.photo.id)):
        best, index = 999, None
        for i, group in enumerate(groups):
            score = _score(group[0], group[-1], frame)
            if score is not None and score < best:
                best, index = score, i
        if index is None:
            groups.append([frame])
        else:
            groups[index].append(frame)
    return groups
