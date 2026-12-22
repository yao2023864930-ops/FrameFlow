from __future__ import annotations

import argparse
import tempfile
import time
from pathlib import Path

from PIL import Image

from frameflow.config import AppConfig
from frameflow.core.scanner.service import ScanService
from frameflow.db.repository import PhotoRepository, ProjectRepository
from frameflow.db.session import Database
from frameflow.paths import AppPaths


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate N test JPEGs and benchmark the real scan pipeline")
    parser.add_argument("--count", type=int, default=2000)
    parser.add_argument("--width", type=int, default=320)
    parser.add_argument("--height", type=int, default=240)
    args = parser.parse_args()

    root = Path(tempfile.mkdtemp(prefix="frameflow_bench_"))
    photos_dir = root / "photos"
    photos_dir.mkdir()
    print(f"workdir: {root}")

    t0 = time.perf_counter()
    for index in range(args.count):
        image = Image.new(
            "RGB",
            (args.width, args.height),
            ((index * 7) % 255, (index * 13) % 255, (index * 29) % 255),
        )
        image.save(photos_dir / f"IMG_{index:05d}.jpg", "JPEG", quality=85)
    print(f"generated {args.count} files in {time.perf_counter() - t0:.2f}s")

    paths = AppPaths.create(root / "data")
    database = Database(paths.db_path)
    database.create_schema()
    projects = ProjectRepository(database)
    photos = PhotoRepository(database)
    project = projects.create("benchmark", photos_dir, None, "")
    service = ScanService(projects, photos, AppConfig())

    t0 = time.perf_counter()
    summary = service.scan(project.id, photos_dir, recursive=True)
    elapsed = time.perf_counter() - t0
    print(
        f"scan: discovered={summary.discovered} indexed={summary.indexed} "
        f"errors={summary.errors} elapsed={elapsed:.2f}s rate={summary.indexed / max(elapsed, 0.001):.0f}/s"
    )

    rows = photos.list_for_project(project.id)
    assert len(rows) == args.count
    database.dispose()
    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
