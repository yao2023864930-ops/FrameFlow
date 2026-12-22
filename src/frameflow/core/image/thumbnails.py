from __future__ import annotations

import hashlib
import io
import logging
import os
import threading
import uuid
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from frameflow.config import RAW_EXTENSIONS
from frameflow.core.models import PhotoRecord
from frameflow.paths import AppPaths


LOGGER = logging.getLogger("frameflow.thumbnails")


class ThumbnailError(Exception):
    pass


def thumbnail_relative_path(
    project_id: str, photo: PhotoRecord, size: int
) -> str:
    digest = hashlib.sha1(
        f"oriented-v2|{project_id}|{photo.file_hash}|{photo.relative_path}|{photo.file_size}|{photo.file_mtime_ns}|{size}".encode(
            "utf-8", errors="surrogatepass"
        )
    ).hexdigest()
    return f"thumbs/{project_id}/{digest[:2]}/{digest}.jpg"


def thumbnail_absolute_path(paths: AppPaths, relative_path: str) -> Path:
    candidate = (paths.cache_dir / relative_path).resolve()
    if not candidate.is_relative_to(paths.cache_dir.resolve()):
        raise ValueError("thumbnail path escapes cache directory")
    return candidate


def orient_preview(image: Image.Image, flip: int) -> Image.Image:
    # LibRaw applies camera rotation during postprocess, not extract_thumb.
    operation = {3: Image.Transpose.ROTATE_180, 5: Image.Transpose.ROTATE_90,
                 6: Image.Transpose.ROTATE_270}.get(flip)
    return image.transpose(operation) if operation is not None else image


class ThumbnailGenerator:
    def __init__(self, paths: AppPaths, size: int = 512, quality: int = 88):
        self.paths = paths
        self.size = size
        self.quality = quality
        self._locks = [threading.Lock() for _ in range(64)]

    def ensure(self, project_id: str, photo: PhotoRecord) -> str:
        relative = thumbnail_relative_path(project_id, photo, self.size)
        # The visible grid and local analysis may need the same photo concurrently.
        with self._locks[hash(relative) % len(self._locks)]:
            target = thumbnail_absolute_path(self.paths, relative)
            if target.exists() and target.stat().st_size > 0:
                return relative
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                self._render(Path(photo.file_path), photo.file_format, target)
            except Exception as exc:
                raise ThumbnailError(str(exc)) from exc
        return relative

    def _render(self, source: Path, file_format: str, target: Path) -> None:
        suffix = source.suffix.casefold()
        if suffix in RAW_EXTENSIONS:
            image = self._raw_image(source)
        else:
            image = self._regular_image(source)
        temporary = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            image = image.convert("RGB")
            image.thumbnail((self.size, self.size), Image.Resampling.LANCZOS)
            image.save(
                temporary,
                "JPEG",
                quality=self.quality,
                optimize=True,
                progressive=True,
            )
            os.replace(temporary, target)
        finally:
            image.close()
            temporary.unlink(missing_ok=True)

    def _regular_image(self, source: Path) -> Image.Image:
        with Image.open(source) as opened:
            if source.suffix.casefold() in {".jpg", ".jpeg"}:
                opened.draft("RGB", (self.size * 2, self.size * 2))
            image = ImageOps.exif_transpose(opened)
            image.load()
            return image.copy()

    def _raw_image(self, source: Path) -> Image.Image:
        try:
            import rawpy
        except Exception as exc:  # pragma: no cover - dependency error
            raise ThumbnailError("rawpy is not available") from exc

        try:
            with rawpy.imread(str(source)) as raw:
                extracted = None
                try:
                    thumb = raw.extract_thumb()
                    if thumb.format == rawpy.ThumbFormat.JPEG:
                        extracted = Image.open(io.BytesIO(thumb.data))
                        extracted.draft("RGB", (self.size * 2, self.size * 2))
                        extracted.load()
                    elif thumb.format == rawpy.ThumbFormat.BITMAP:
                        from PIL import Image as PILImage

                        extracted = PILImage.fromarray(thumb.data)
                except Exception as exc:
                    LOGGER.debug("embedded RAW preview unavailable for %s: %s", source, exc)

                if extracted is not None and max(extracted.size) >= int(self.size * 0.6):
                    return orient_preview(extracted, raw.sizes.flip)
                if extracted is not None:
                    extracted.close()

                rgb = raw.postprocess(
                    use_camera_wb=True,
                    half_size=True,
                    no_auto_bright=True,
                    output_bps=8,
                )
                return Image.fromarray(rgb)
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise ThumbnailError(f"RAW decode failed: {exc}") from exc
