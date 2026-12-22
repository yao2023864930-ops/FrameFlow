from __future__ import annotations

import hashlib
import os
import shutil
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable

from frameflow.config import RAW_EXTENSIONS
from frameflow.core.export.ratings import rating_slot
from frameflow.core.storage.source import fingerprint
from frameflow.core.models import PhotoRecord, ProjectRecord
from frameflow.core.storage.device import is_removable_volume, volume_identity


class ExportError(Exception):
    pass


class ExportConflictError(ExportError):
    def __init__(self, message: str, items: list["ExportItem"]):
        super().__init__(message)
        self.items = items


@dataclass(slots=True)
class ExportItem:
    photo_id: int
    source: Path
    target: Path
    relative_path: str
    size: int
    source_root: Path
    target_root: Path
    volume_id: str | None
    mtime: int
    sample: str | None
    rating: int | None = None
    output_digest: str | None = None
    status: str = "pending"
    error: str | None = None


@dataclass(slots=True)
class ExportPlan:
    project_id: str
    source_root: Path
    target_dir: Path
    strategy: str
    items: list[ExportItem] = field(default_factory=list)
    fresh: bool = False
    conflicts: list[ExportItem] = field(default_factory=list)

    @property
    def selected_count(self) -> int:
        return len(self.items)

    @property
    def total_bytes(self) -> int:
        return sum(item.size for item in self.items if item.status != "skipped")


@dataclass(slots=True)
class ExportSummary:
    copied: int = 0
    skipped: int = 0
    failed: int = 0
    bytes_copied: int = 0
    cancelled: bool = False
    error_message: str | None = None
    failed_items: list[ExportItem] = field(default_factory=list)


ProgressCallback = Callable[[int, int, str], None]


class ExportService:
    def build_plan(
        self,
        project: ProjectRecord,
        photos: list[PhotoRecord],
        target_dir: Path,
        strategy: str = "skip",
        *,
        ratings: set[int] | None = None,
        embed: bool = False,
        fresh: bool = False,
        flat: bool = False,
    ) -> ExportPlan:
        if strategy not in {"skip", "rename", "cancel"}:
            raise ExportError("invalid conflict strategy")
        source_root = Path(project.source_path).expanduser().resolve()
        target = Path(target_dir).expanduser().resolve()
        if target == source_root or source_root in target.parents:
            raise ExportError("目标目录不能位于源照片目录内（源目录只读）")
        if is_removable_volume(source_root):
            source_volume = volume_identity(source_root).volume_id
            target_volume = volume_identity(target).volume_id
            if source_volume and target_volume and source_volume == target_volume:
                raise ExportError("目标目录不能位于源 SD 卡/可移动卷上（源卡只读）")
        if ratings is None:  # Legacy service clients only
            selected = [p for p in photos if p.selection_status == "SELECTED"]
        else:
            selected = [p for p in photos if p.project_id == project.id
                        and Path(p.file_name).suffix.lower() in RAW_EXTENSIONS
                        and p.rating in ratings and p.scan_status != "MISSING"]
        if fresh and target.exists():
            raise ExportError("本次交接需要新目录，请重新选择")
        if embed and any(p.file_format != "NEF" for p in selected):
            raise ExportError("内嵌星级仅支持带标准评分字段的 NEF，请选择原样复制")
        if not selected:
            raise ExportError("没有符合条件的照片可导出")

        plan = ExportPlan(
            project_id=project.id,
            source_root=source_root,
            target_dir=target,
            strategy=strategy,
            fresh=fresh,
        )
        used_names: set[str] = set()
        for photo in selected:
            relative = PurePosixPath(photo.relative_path)
            if relative.is_absolute() or ".." in relative.parts:
                raise ExportError("无效的相对路径")
            target_path = target.joinpath(*relative.parts)
            if flat:
                # Lightroom can browse the whole batch without enabling subfolders.
                target_path = target / relative.name
                suffix = 1
                while target_path.name.casefold() in used_names:
                    target_path = target / f"{relative.stem} ({suffix}){relative.suffix}"
                    suffix += 1
                used_names.add(target_path.name.casefold())
            item = ExportItem(
                photo_id=photo.id,
                source=Path(photo.file_path),
                target=target_path,
                relative_path=relative.as_posix(),
                size=photo.file_size,
                source_root=source_root,
                target_root=target,
                volume_id=project.source_volume_id,
                mtime=photo.file_mtime_ns,
                sample=photo.file_hash,
                rating=photo.rating if embed else None,
            )
            self._guard(item)
            if target_path.exists():
                plan.conflicts.append(item)
                if strategy == "skip":
                    item.status = "skipped"
                elif strategy == "rename":
                    item.target = self._unique_target(target_path)
                elif strategy == "cancel":
                    item.status = "conflict"
            plan.items.append(item)

        if strategy == "cancel" and plan.conflicts:
            raise ExportConflictError(
                f"目标目录已有 {len(plan.conflicts)} 个同名文件，已按设置取消导出",
                plan.conflicts,
            )
        return plan

    def execute(
        self,
        plan: ExportPlan,
        cancel_event: threading.Event | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> ExportSummary:
        cancel_event = cancel_event or threading.Event()
        summary = ExportSummary()
        for item in plan.items:
            self._guard(item)
        plan.target_dir.mkdir(parents=True, exist_ok=not plan.fresh)
        total = len(plan.items)
        for index, item in enumerate(plan.items, start=1):
            if cancel_event.is_set():
                summary.cancelled = True
                break
            if item.status == "skipped":
                summary.skipped += 1
                if on_progress:
                    on_progress(index, total, item.relative_path)
                continue
            try:
                self._copy_one(item, plan.strategy)
                if item.status == "skipped":
                    summary.skipped += 1
                else:
                    item.status = "copied"
                    summary.copied += 1
                    summary.bytes_copied += item.size
            except Exception as exc:
                item.status = "failed"
                item.error = f"{type(exc).__name__}: {exc}"
                summary.failed += 1
                summary.failed_items.append(item)
            if on_progress:
                on_progress(index, total, item.relative_path)
        if on_progress:
            on_progress(total, total, "")
        return summary

    def retry_failed(
        self,
        items: list[ExportItem],
        strategy: str,
        cancel_event: threading.Event | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> ExportSummary:
        summary = ExportSummary()
        total = len(items)
        for index, item in enumerate(items, start=1):
            if cancel_event is not None and cancel_event.is_set():
                summary.cancelled = True
                break
            try:
                target = item.target
                if target.exists():
                    if strategy == "skip":
                        item.status = "skipped"
                        summary.skipped += 1
                        continue
                    if strategy == "rename":
                        item.target = self._unique_target(target)
                    elif strategy == "cancel":
                        raise ExportError("目标文件已存在")
                self._copy_one(item, strategy)
                if item.status == "skipped":
                    summary.skipped += 1
                else:
                    item.status = "copied"
                    summary.copied += 1
                    summary.bytes_copied += item.size
            except Exception as exc:
                item.status = "failed"
                item.error = f"{type(exc).__name__}: {exc}"
                summary.failed += 1
                summary.failed_items.append(item)
            if on_progress:
                on_progress(index, total, item.relative_path)
        return summary

    @staticmethod
    def _guard(item: ExportItem) -> None:
        target = item.target.resolve()
        root = item.source_root
        if (target.is_relative_to(root) or not target.is_relative_to(item.target_root)
                or target != item.target or item.target_root.resolve() != item.target_root):
            raise ExportError("导出路径可能写入源目录或已被重定向")
        if (item.source.resolve() != root / item.relative_path or
                not item.source.resolve().is_relative_to(root)):
            raise ExportError("照片路径已变化，请重新扫描")
        if item.volume_id and volume_identity(root).volume_id != item.volume_id:
            raise ExportError("源设备已变化，请重新扫描")
        if is_removable_volume(root):
            ancestor = next((p for p in target.parents if p.exists()), None)
            volume = volume_identity(ancestor).volume_id if ancestor else None
            if not volume or root.anchor == target.anchor or volume == volume_identity(root).volume_id:
                raise ExportError("无法确认目标位于源卡以外")

    def _copy_one(self, item: ExportItem, strategy: str) -> None:
        self._guard(item)
        source = item.source
        if not source.is_file():
            raise ExportError("源文件不存在或不可读")
        if (source.stat().st_mtime_ns != item.mtime or
                (item.sample and fingerprint(source) != item.sample)):
            raise ExportError("原片已变更，请重新扫描并确认星级")
        slot = rating_slot(source) if item.rating is not None else None
        target = item.target
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if strategy == "skip":
                item.status = "skipped"
                return
            if strategy == "rename":
                target = self._unique_target(target)
                item.target = target
            else:
                raise ExportError("目标文件已存在，禁止静默覆盖")
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.part")
        original_hash = hashlib.sha256()
        replaced = False
        source_size = 0
        try:
            with source.open("rb") as source_handle, temporary.open("xb") as target_handle:
                while True:
                    chunk = source_handle.read(1024 * 1024)
                    if not chunk:
                        break
                    original_hash.update(chunk)
                    if slot and source_size <= slot[0] < source_size + len(chunk):
                        pos = slot[0] - source_size
                        if chunk[pos:pos+1] != slot[1] or item.rating not in range(6):
                            raise ExportError("评分字段校验失败")
                        replacement = str(item.rating).encode("ascii")
                        chunk = chunk[:pos] + replacement + chunk[pos+1:]
                        replaced = True
                    source_size += len(chunk)
                    target_handle.write(chunk)
                target_handle.flush()
                os.fsync(target_handle.fileno())
            if source_size != item.size:
                raise ExportError(f"复制大小不一致：源 {source_size}，索引 {item.size}")
            if temporary.stat().st_size != source_size:
                raise ExportError("目标文件大小校验失败")
            if slot and not replaced:
                raise ExportError("未找到原片评分位置")
            # Read the output back. Undo only the expected byte in memory and
            # compare the full reconstructed stream to the unmodified input.
            target_hash = hashlib.sha256()
            restored_hash = hashlib.sha256() if slot else target_hash
            read_size = 0
            with temporary.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    target_hash.update(chunk)
                    if slot:
                        if read_size <= slot[0] < read_size + len(chunk):
                            pos = slot[0] - read_size
                            if chunk[pos:pos+1] != replacement:
                                raise ExportError("副本星级读回校验失败")
                            chunk = chunk[:pos] + slot[1] + chunk[pos+1:]
                        restored_hash.update(chunk)
                    read_size += len(chunk)
            if restored_hash.digest() != original_hash.digest():
                raise ExportError("目标文件 SHA-256 校验失败")
            if target.exists():
                if strategy == "skip":
                    item.status = "skipped"
                    temporary.unlink(missing_ok=True)
                    return
                if strategy == "rename":
                    target = self._unique_target(target)
                    item.target = target
                else:
                    raise ExportError("目标文件在导出期间出现同名文件，已停止覆盖")
            self._guard(item)
            if source.stat().st_mtime_ns != item.mtime:
                raise ExportError("复制期间原片发生变化")
            if os.name == "nt":
                os.rename(temporary, target)  # Windows fails if the target already exists
            else:
                os.link(temporary, target)
                temporary.unlink()
            try:
                item.output_digest = target_hash.hexdigest()
                shutil.copystat(source, target)
            except OSError:
                pass
        except Exception:
            try:
                if temporary.exists():
                    temporary.unlink()
            except OSError:
                pass
            raise

    @staticmethod
    def _unique_target(target: Path) -> Path:
        for index in range(1, 1000):
            candidate = target.with_name(f"{target.stem} ({index}){target.suffix}")
            if not candidate.exists():
                return candidate
        raise ExportError("无法生成不冲突的目标文件名")
