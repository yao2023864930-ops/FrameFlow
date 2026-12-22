from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path


LOGGER = logging.getLogger("frameflow.exiftool")


@lru_cache(maxsize=1)
def find_exiftool() -> Path | None:
    candidates: list[Path] = []
    override = os.environ.get("FRAMEFLOW_EXIFTOOL")
    if override:
        candidates.append(Path(override).expanduser())

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "exiftool" / "ExifTool.exe")
        candidates.append(Path(meipass) / "exiftool" / "exiftool")

    project_resource = Path(__file__).resolve().parents[4] / "resources" / "exiftool" / "ExifTool.exe"
    candidates.append(project_resource)

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "Programs" / "ExifTool" / "ExifTool.exe")

    for name in ("exiftool", "ExifTool.exe"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def read_metadata(path: Path) -> dict | None:
    executable = find_exiftool()
    if executable is None:
        return None
    command = [
        str(executable),
        "-j",
        "-n",
        "-EXIF:all",
        "-GPS:all",
        "-XMP:all",
        "-charset",
        "filename=UTF8",
        str(path),
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            timeout=10,
            check=False,
            creationflags=creationflags,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        LOGGER.debug("exiftool failed for %s: %s", path, exc)
        return None
    if completed.returncode != 0:
        LOGGER.debug("exiftool returncode %s for %s", completed.returncode, path)
        return None
    try:
        payload = json.loads(completed.stdout.decode("utf-8", errors="replace"))
        if isinstance(payload, list) and payload and isinstance(payload[0], dict):
            return payload[0]
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        LOGGER.debug("exiftool JSON parse failed for %s: %s", path, exc)
    return None
