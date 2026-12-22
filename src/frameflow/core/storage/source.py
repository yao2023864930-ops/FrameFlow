from __future__ import annotations

import hashlib
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


LOGGER = logging.getLogger("frameflow.storage")


@dataclass(frozen=True, slots=True)
class SourceFile:
    relative_path: str
    path: Path
    size: int
    mtime_ns: int


def fingerprint(path: Path) -> str:
    """Fast change detector, independent of the full export checksum."""
    with path.open("rb") as stream:
        sample = stream.read(32768)
        if stream.seek(0, os.SEEK_END) > 32768:
            stream.seek(-32768, os.SEEK_END)
            sample += stream.read()
    return hashlib.sha256(sample).hexdigest()


class SourceReader:
    """Read-only access to a user-selected source tree.

    This class intentionally exposes no write/rename/delete methods. The
    scanner and metadata/thumbnail code receive paths from here and open them
    with mode "rb" only.
    """

    def __init__(self, root: Path):
        self.incomplete = False
        self.root = Path(root).expanduser().resolve()
        if not self.root.is_dir():
            raise NotADirectoryError(f"source directory not found: {self.root}")

    def _resolve(self, relative_path: str) -> Path:
        candidate = (self.root / relative_path).resolve()
        if not candidate.is_relative_to(self.root):
            raise ValueError(f"path escapes source root: {relative_path}")
        return candidate

    def iter_files(
        self,
        extensions: frozenset[str],
        recursive: bool = True,
        excluded_dir_names: tuple[str, ...] = (),
        cancel_event=None,
    ) -> Iterator[SourceFile]:
        excluded = {name.casefold() for name in excluded_dir_names}

        def walk(directory: Path) -> Iterator[SourceFile]:
            try:
                entries = sorted(os.scandir(directory), key=lambda entry: entry.name.casefold())
            except OSError as exc:
                self.incomplete = True
                LOGGER.warning("cannot list %s: %s", directory, exc)
                return
            for entry in entries:
                if cancel_event is not None and cancel_event.is_set():
                    return
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if not recursive:
                            continue
                        if entry.name.casefold() in excluded:
                            continue
                        yield from walk(Path(entry.path))
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    suffix = Path(entry.name).suffix.casefold()
                    if suffix not in extensions:
                        continue
                    stat = entry.stat(follow_symlinks=False)
                except OSError as exc:
                    self.incomplete = True
                    LOGGER.warning("cannot stat %s: %s", entry.path, exc)
                    continue
                path = Path(entry.path).resolve()
                if not path.is_relative_to(self.root):
                    continue
                yield SourceFile(
                    relative_path=path.relative_to(self.root).as_posix(),
                    path=path,
                    size=int(stat.st_size),
                    mtime_ns=int(stat.st_mtime_ns),
                )

        yield from walk(self.root)

    def stat_file(self, relative_path: str) -> os.stat_result:
        return self._resolve(relative_path).stat()

    def read_bytes(self, relative_path: str, limit: int | None = None) -> bytes:
        with self._resolve(relative_path).open("rb") as handle:
            return handle.read(limit) if limit is not None else handle.read()

    def open_read(self, relative_path: str):
        return self._resolve(relative_path).open("rb")
