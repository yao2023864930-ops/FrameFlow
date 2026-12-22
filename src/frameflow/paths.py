from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import platformdirs


APP_NAME = "FrameFlow"


def _base_data_dir() -> Path:
    override = os.environ.get("FRAMEFLOW_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    return Path(platformdirs.user_data_dir(APP_NAME, appauthor=False)).resolve()


@dataclass(frozen=True, slots=True)
class AppPaths:
    data_dir: Path
    db_path: Path
    cache_dir: Path
    thumbs_dir: Path
    previews_dir: Path
    logs_dir: Path
    backups_dir: Path

    @classmethod
    def create(cls, root: Path | None = None) -> "AppPaths":
        data = (root or _base_data_dir()).expanduser().resolve()
        paths = cls(
            data_dir=data,
            db_path=data / "frameflow.db",
            cache_dir=data / "cache",
            thumbs_dir=data / "cache" / "thumbs",
            previews_dir=data / "cache" / "previews",
            logs_dir=data / "logs",
            backups_dir=data / "backups",
        )
        for directory in (
            paths.data_dir,
            paths.cache_dir,
            paths.thumbs_dir,
            paths.previews_dir,
            paths.logs_dir,
            paths.backups_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        return paths


def format_bytes(value: int | None) -> str:
    if value is None:
        return "—"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"
