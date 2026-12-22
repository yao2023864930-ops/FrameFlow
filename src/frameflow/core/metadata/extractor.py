from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import exifread
from PIL import Image

from frameflow.config import RAW_EXTENSIONS, SUPPORTED_EXTENSIONS


LOGGER = logging.getLogger("frameflow.metadata")


@dataclass(slots=True)
class PhotoMetadata:
    width: int | None = None
    height: int | None = None
    capture_time: str | None = None
    camera_model: str | None = None
    lens_model: str | None = None
    focal_length: float | None = None
    aperture: float | None = None
    shutter_speed: str | None = None
    iso: int | None = None
    exposure_compensation: float | None = None
    orientation: int | None = None
    gps_lat: float | None = None
    gps_lon: float | None = None


class MetadataError(Exception):
    pass


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _ratio(value: Any) -> float | None:
    if value is None:
        return None
    try:
        if hasattr(value, "num") and hasattr(value, "den"):
            denominator = float(value.den)
            return float(value.num) / denominator if denominator else None
        values = getattr(value, "values", None)
        if values is not None and not isinstance(value, (str, bytes)):
            return _ratio(values)
        if isinstance(value, (list, tuple)) and value:
            return _ratio(value[0])
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _shutter_seconds(value: float | None) -> str | None:
    if value is None or value <= 0:
        return None
    if value >= 1:
        return f"{value:g} s"
    return f"1/{round(1 / value):d} s"


def _int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        values = getattr(value, "values", None)
        if values is not None and not isinstance(value, (str, bytes)):
            return _int(values)
        if isinstance(value, (list, tuple)) and value:
            value = value[0]
        return int(float(str(value)))
    except (TypeError, ValueError):
        return None


def _normalize_datetime(value: Any) -> str | None:
    text = _text(value)
    if not text:
        return None
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M"):
        try:
            from datetime import datetime

            return datetime.strptime(text, fmt).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    return text


def _gps_decimal(value: Any, ref: Any) -> float | None:
    if value is None:
        return None
    try:
        parts = list(value.values) if hasattr(value, "values") else list(value)
        if len(parts) < 3:
            return None
        degrees = _ratio(parts[0])
        minutes = _ratio(parts[1])
        seconds = _ratio(parts[2])
        if degrees is None or minutes is None or seconds is None:
            return None
        decimal = degrees + minutes / 60.0 + seconds / 3600.0
        direction = (_text(ref) or "").upper()
        if direction in {"S", "W"}:
            decimal = -decimal
        return round(decimal, 7)
    except Exception:
        return None


def _orientation(value: Any) -> int | None:
    text = _text(value)
    if not text:
        return None
    mapping = {
        "Horizontal (normal)": 1,
        "Mirrored horizontal": 2,
        "Rotated 180": 3,
        "Mirrored vertical": 4,
        "Mirrored horizontal then rotated 90 CCW": 5,
        "Rotated 90 CW": 6,
        "Mirrored horizontal then rotated 90 CW": 7,
        "Rotated 90 CCW": 8,
    }
    for label, number in mapping.items():
        if label.casefold() in text.casefold():
            return number
    try:
        return int(float(text))
    except ValueError:
        return None


def _shutter(value: Any) -> str | None:
    text = _text(value)
    if not text:
        return None
    if text.startswith("1/"):
        return text
    seconds = _ratio(value)
    if seconds is None or seconds <= 0:
        return text
    if seconds >= 1:
        return f"{seconds:g} s"
    return f"1/{round(1 / seconds):d} s"


def _dimensions_from_pillow(path: Path) -> tuple[int | None, int | None]:
    try:
        with Image.open(path) as image:
            return int(image.width), int(image.height)
    except Exception:
        return None, None


def _dimensions_from_rawpy(path: Path) -> tuple[int | None, int | None]:
    try:
        import rawpy

        with rawpy.imread(str(path)) as raw:
            sizes = raw.sizes
            return int(sizes.width), int(sizes.height)
    except Exception:
        return None, None


def _apply_exiftool(metadata: PhotoMetadata, data: dict[str, Any]) -> None:
    width = _int(data.get("ExifImageWidth") or data.get("ImageWidth"))
    height = _int(data.get("ExifImageHeight") or data.get("ImageHeight"))
    if width and height:
        metadata.width, metadata.height = width, height
    metadata.capture_time = _normalize_datetime(
        data.get("DateTimeOriginal") or data.get("CreateDate")
    ) or metadata.capture_time
    metadata.camera_model = _text(data.get("Model")) or metadata.camera_model
    metadata.lens_model = _text(data.get("LensModel")) or metadata.lens_model
    metadata.focal_length = _float(data.get("FocalLength")) or metadata.focal_length
    metadata.aperture = _float(data.get("FNumber")) or metadata.aperture
    shutter = _shutter_seconds(_float(data.get("ExposureTime")))
    if shutter:
        metadata.shutter_speed = shutter
    iso = _int(data.get("ISO") or data.get("RecommendedExposureIndex"))
    if iso:
        metadata.iso = iso
    exposure = _float(data.get("ExposureCompensation"))
    if exposure is not None:
        metadata.exposure_compensation = exposure
    orientation = _int(data.get("Orientation"))
    if orientation:
        metadata.orientation = orientation

    latitude = _float(data.get("GPSLatitude"))
    longitude = _float(data.get("GPSLongitude"))
    if latitude is not None and longitude is not None:
        if str(data.get("GPSLatitudeRef", "")).upper().startswith("S"):
            latitude = -abs(latitude)
        if str(data.get("GPSLongitudeRef", "")).upper().startswith("W"):
            longitude = -abs(longitude)
        metadata.gps_lat = round(latitude, 7)
        metadata.gps_lon = round(longitude, 7)


def extract_metadata(path: Path, file_format: str) -> PhotoMetadata:
    """Read metadata without modifying the source file.

    ExifRead covers JPEG and TIFF-based RAW. Pillow fills dimensions for
    regular images. RAW dimensions fall back to rawpy metadata only.
    """
    suffix = path.suffix.casefold()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise MetadataError(f"unsupported extension: {suffix}")

    metadata = PhotoMetadata()
    tags: dict[str, Any] = {}
    if suffix != ".cr3":
        try:
            with path.open("rb") as handle:
                tags = exifread.process_file(handle, details=False, strict=False)
        except Exception as exc:
            LOGGER.debug("exifread failed for %s: %s", path, exc)

    if tags:
        metadata.width = _int(tags.get("EXIF ExifImageWidth") or tags.get("Image ImageWidth"))
        metadata.height = _int(tags.get("EXIF ExifImageLength") or tags.get("Image ImageLength"))
        metadata.capture_time = _normalize_datetime(
            tags.get("EXIF DateTimeOriginal") or tags.get("EXIF DateTimeDigitized") or tags.get("Image DateTime")
        )
        metadata.camera_model = _text(tags.get("Image Model"))
        metadata.lens_model = _text(tags.get("EXIF LensModel"))
        if not metadata.lens_model:
            lens_spec = tags.get("EXIF LensSpecification")
            if lens_spec is not None:
                metadata.lens_model = _text(lens_spec)
        metadata.focal_length = _ratio(tags.get("EXIF FocalLength"))
        metadata.aperture = _ratio(tags.get("EXIF FNumber"))
        metadata.shutter_speed = _shutter(tags.get("EXIF ExposureTime"))
        metadata.iso = _int(
            tags.get("EXIF ISOSpeedRatings")
            or tags.get("EXIF PhotographicSensitivity")
            or tags.get("EXIF ISO")
        )
        metadata.exposure_compensation = _ratio(tags.get("EXIF ExposureBiasValue"))
        metadata.orientation = _orientation(tags.get("Image Orientation"))
        metadata.gps_lat = _gps_decimal(tags.get("GPS GPSLatitude"), tags.get("GPS GPSLatitudeRef"))
        metadata.gps_lon = _gps_decimal(tags.get("GPS GPSLongitude"), tags.get("GPS GPSLongitudeRef"))

    exiftool_data: dict[str, Any] | None = None
    if suffix == ".cr3" or (suffix in RAW_EXTENSIONS and not metadata.camera_model):
        from frameflow.core.metadata.exiftool import read_metadata

        exiftool_data = read_metadata(path)
        if exiftool_data:
            _apply_exiftool(metadata, exiftool_data)

    if suffix in RAW_EXTENSIONS:
        if (
            metadata.width is None
            or metadata.height is None
            or metadata.width < 1000
            or metadata.height < 1000
        ):
            raw_width, raw_height = _dimensions_from_rawpy(path)
            if raw_width and raw_height:
                metadata.width, metadata.height = raw_width, raw_height
    elif metadata.width is None or metadata.height is None:
        metadata.width, metadata.height = _dimensions_from_pillow(path)

    if metadata.width is None and metadata.height is None and not tags and exiftool_data is None:
        raise MetadataError("no readable metadata or image header")

    return metadata
