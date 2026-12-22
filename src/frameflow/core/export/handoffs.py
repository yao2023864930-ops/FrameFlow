"""Private Lightroom batches. Only explicitly registered, unchanged batches are recyclable."""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from frameflow.config import RAW_EXTENSIONS
from frameflow.core.export.service import ExportError, ExportPlan


class Handoffs:
    def __init__(self, data_dir: Path):
        self.root = data_dir.resolve() / "Lightroom"
        self.roots = (self.root,)
        # Lightroom on Windows can fail to restore a local folder under hidden AppData.
        # Keep custom data directories (including isolated QA sessions) self-contained.
        local = os.environ.get("LOCALAPPDATA")
        if local and data_dir.resolve() == (Path(local) / "FrameFlow").resolve():
            self.root = Path.home().resolve() / "FrameFlow" / "Lightroom"
            self.roots = (self.root, *self.roots)

    def contains(self, path: Path):
        return any(path.resolve().is_relative_to(root) for root in self.roots)

    def _check(self, folder: Path):
        if (not re.fullmatch(r"LR_\d{8}_\d{6}_[a-f0-9]{12}", folder.name)
                or folder.parent not in self.roots or folder.parent.resolve() != folder.parent
                or folder.resolve() != folder or folder.is_symlink() or folder.is_junction()):
            raise ExportError("临时目录路径异常，请手动检查。")

    def new_folder(self):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        folder = self.root / f"LR_{stamp}_{uuid4().hex[:12]}"
        self._check(folder)
        return folder

    def record(self, plan: ExportPlan):
        folder = plan.target_dir
        self._check(folder)
        if not folder.is_dir():
            raise ExportError("找不到临时副本目录")
        files = {}
        for item in plan.items:
            if item.status == "copied":
                if item.target.parent != folder or not item.output_digest:
                    raise ExportError("无法确认副本来源")
                files[item.target.name] = item.output_digest
        manifest = folder.with_suffix(".json")
        temp = manifest.with_suffix(f".{uuid4().hex}.tmp")
        with temp.open("x", encoding="utf-8") as handle:
            json.dump(files, handle, ensure_ascii=False)
        temp.replace(manifest)

    def batches(self) -> list[Path]:
        result = []
        for root in self.roots:
            if root.resolve() != root:
                continue
            for folder in root.glob("LR_*"):
                try:
                    self._check(folder)
                    if folder.is_dir() and any(p.suffix.lower() in RAW_EXTENSIONS for p in folder.iterdir()):
                        result.append(folder)
                except (OSError, ExportError):
                    continue
        return sorted(result, key=lambda p: p.name, reverse=True)

    def contents(self, folder: Path):
        """List the registered RAWs and matching Lightroom edits without touching file contents."""
        self._check(folder)
        manifest = folder.with_suffix(".json")
        if not manifest.is_file() or manifest.is_symlink():
            raise ExportError("没有完整的交接记录，请手动核对文件夹。")
        files = json.loads(manifest.read_text("utf-8"))
        error = ExportError("副本有变更或存在额外文件（如 Lightroom 编辑记录），已保留整个目录。")
        if not isinstance(files, dict) or not files:
            raise error
        entries = list(folder.iterdir())
        if not set(files).issubset({p.name for p in entries}):
            raise error
        stems = {Path(name).stem.casefold() for name in files}
        edits = set()
        for path in entries:
            if (not path.is_file()
                    or path.is_symlink() or path.resolve() != path or path.stat().st_nlink != 1):
                raise error
            if path.name in files and path.suffix.lower() in RAW_EXTENSIONS:
                continue
            if (path.name not in files and path.suffix.lower() in {".xmp", ".acr"}
                    and path.stem.casefold() in stems):
                edits.add(path.name)
                continue
            raise error
        return files, edits

    def verify(self, folder: Path, *, preserve_edits=False):
        files, edits = self.contents(folder)
        if edits and not preserve_edits:
            raise ExportError("存在 Lightroom 编辑记录，已保留整个目录。")
        for name, expected in files.items():
            path = folder / name
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                    raise ExportError("RAW 副本内容已发生变化，已保留整个目录。")
        if self.contents(folder) != (files, edits):
            raise ExportError("核对期间文件已变化，请重新检查。")
        return files, edits
