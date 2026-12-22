from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final


SUPPORTED_EXTENSIONS: Final[dict[str, str]] = {
    ".jpg": "JPG",
    ".jpeg": "JPG",
    ".png": "PNG",
    ".tif": "TIFF",
    ".tiff": "TIFF",
    ".arw": "ARW",
    ".cr2": "CR2",
    ".cr3": "CR3",
    ".nef": "NEF",
}

RAW_EXTENSIONS: Final[frozenset[str]] = frozenset({".arw", ".cr2", ".cr3", ".nef"})


@dataclass(slots=True)
class AppConfig:
    recursive: bool = True
    raw_only: bool = False
    thumbnail_size: int = 512
    thumbnail_quality: int = 88
    effects: str = "full"  # full | reduced | off
    excluded_dir_names: tuple[str, ...] = field(
        default_factory=lambda: ("__MACOSX", ".thumbnails", "$RECYCLE.BIN", "System Volume Information")
    )

    @property
    def supported_extensions(self) -> frozenset[str]:
        return RAW_EXTENSIONS if self.raw_only else frozenset(SUPPORTED_EXTENSIONS)


DEFAULT_CONFIG = AppConfig()
