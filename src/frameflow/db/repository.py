from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import case, delete, func, or_, select, update

from frameflow.core.models import PhotoRecord, ProjectRecord
from frameflow.db.models import Photo, PhotoMetric, Project, Selection
from frameflow.db.session import Database


LOGGER = logging.getLogger("frameflow.db.repo")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _to_project(project: Project) -> ProjectRecord:
    return ProjectRecord(
        id=project.id,
        name=project.name,
        source_path=project.source_path,
        source_volume_id=project.source_volume_id,
        source_relative_root=project.source_relative_root,
        photo_count=project.photo_count,
        selected_count=project.selected_count,
        scan_status=project.scan_status,
        ai_status=project.ai_status,
        created_at=project.created_at,
        updated_at=project.updated_at,
        last_opened_at=project.last_opened_at,
        scan_generation=project.scan_generation,
    )


def _to_photo(
    photo: Photo, selection: Selection | None = None, metric: PhotoMetric | None = None
) -> PhotoRecord:
    return PhotoRecord(
        id=photo.id,
        project_id=photo.project_id,
        file_path=photo.file_path,
        relative_path=photo.relative_path,
        file_name=photo.file_name,
        file_size=photo.file_size,
        file_format=photo.file_format,
        file_mtime_ns=photo.file_mtime_ns,
        file_hash=photo.file_hash,
        width=photo.width,
        height=photo.height,
        capture_time=photo.capture_time,
        camera_model=photo.camera_model,
        lens_model=photo.lens_model,
        focal_length=photo.focal_length,
        aperture=photo.aperture,
        shutter_speed=photo.shutter_speed,
        iso=photo.iso,
        exposure_compensation=photo.exposure_compensation,
        orientation=photo.orientation,
        gps_lat=photo.gps_lat,
        gps_lon=photo.gps_lon,
        thumbnail_path=photo.thumbnail_path,
        thumbnail_status=photo.thumbnail_status,
        scan_status=photo.scan_status,
        error_message=photo.error_message,
        pair_key=photo.pair_key,
        selection_status=selection.status if selection else "UNDECIDED",
        rating=selection.rating if selection else 0,
        color_label=selection.color_label if selection else None,
        is_favorite=bool(selection.is_favorite) if selection else False,
        sharpness=metric.sharpness if metric else None,
        phash=metric.phash if metric else None,
    )


class ProjectRepository:
    def __init__(self, database: Database):
        self.db = database

    def create(
        self,
        name: str,
        source_path: Path,
        source_volume_id: str | None,
        source_relative_root: str | None,
    ) -> ProjectRecord:
        project = Project(
            id=str(uuid.uuid4()),
            name=name,
            source_path=str(source_path),
            source_volume_id=source_volume_id,
            source_relative_root=source_relative_root,
            created_at=_now(),
            updated_at=_now(),
            last_opened_at=_now(),
            status="ACTIVE",
            scan_status="IDLE",
            ai_status="OFF",
            photo_count=0,
            selected_count=0,
            scan_generation=0,
        )
        with self.db.write_session() as session:
            session.add(project)
            session.flush()
            return _to_project(project)

    def get(self, project_id: str) -> ProjectRecord | None:
        with self.db.session() as session:
            project = session.get(Project, project_id)
            return _to_project(project) if project else None

    def find_by_location(
        self,
        source_path: Path,
        source_volume_id: str | None,
        source_relative_root: str | None,
    ) -> ProjectRecord | None:
        with self.db.session() as session:
            project = None
            if source_volume_id and source_relative_root is not None:
                project = session.scalar(
                    select(Project).where(
                        Project.source_volume_id == source_volume_id,
                        Project.source_relative_root == source_relative_root,
                    )
                )
            if project is None and not source_volume_id:
                project = session.scalar(select(Project).where(
                    Project.source_path == str(source_path), Project.source_volume_id.is_(None)
                ))
            return _to_project(project) if project else None

    def list_recent(self, limit: int = 10) -> list[ProjectRecord]:
        with self.db.session() as session:
            projects = session.scalars(
                select(Project).order_by(Project.last_opened_at.desc()).limit(limit)
            ).all()
            return [_to_project(p) for p in projects]

    def touch_opened(self, project_id: str, source: Path | None = None) -> None:
        with self.db.write_session() as session:
            project = session.get(Project, project_id)
            if project:
                if source is not None:
                    project.source_path = str(source)
                project.last_opened_at = _now()
                project.updated_at = _now()

    def begin_scan(self, project_id: str) -> int:
        with self.db.write_session() as session:
            project = session.get(Project, project_id)
            if project is None:
                raise KeyError(f"project not found: {project_id}")
            project.scan_generation += 1
            project.scan_status = "SCANNING"
            project.updated_at = _now()
            return project.scan_generation

    def finish_scan(
        self,
        project_id: str,
        status: str,
        photo_count: int,
        selected_count: int | None = None,
    ) -> None:
        with self.db.write_session() as session:
            project = session.get(Project, project_id)
            if project is None:
                return
            if selected_count is None:
                selected_count = int(
                    session.scalar(
                        select(func.count(Selection.id))
                        .join(Photo, Photo.id == Selection.photo_id)
                        .where(
                            Photo.project_id == project_id,
                            Selection.status == "SELECTED",
                        )
                    )
                    or 0
                )
            project.scan_status = status
            project.photo_count = photo_count
            project.selected_count = selected_count
            project.updated_at = _now()

    def update_counts(self, project_id: str, photo_count: int, selected_count: int | None = None) -> None:
        self.finish_scan(project_id, "DONE", photo_count, selected_count)


class PhotoRepository:
    def __init__(self, database: Database):
        self.db = database

    def upsert_many(
        self, project_id: str, records: list[PhotoRecord], scan_generation: int
    ) -> list[PhotoRecord]:
        if not records:
            return []
        with self.db.write_session() as session:
            existing: dict[str, Photo] = {}
            for offset in range(0, len(records), 400):
                chunk = records[offset : offset + 400]
                paths = [record.relative_path for record in chunk]
                rows = session.scalars(
                    select(Photo).where(
                        Photo.project_id == project_id,
                        Photo.relative_path.in_(paths),
                    )
                ).all()
                existing.update({row.relative_path: row for row in rows})

            result: list[PhotoRecord] = []
            for record in records:
                row = existing.get(record.relative_path)
                if row and (row.file_size != record.file_size or
                            row.file_mtime_ns != record.file_mtime_ns or
                            (row.file_hash and record.file_hash and row.file_hash != record.file_hash)):
                    # Keep earlier selections attached to the old revision only.
                    row.scan_status = "REPLACED"
                    row.relative_path = f".frameflow-history/{row.id}/{row.relative_path}"
                    session.flush()
                    row = None
                if row is None:
                    row = Photo(
                        project_id=project_id,
                        file_path=record.file_path,
                        relative_path=record.relative_path,
                        file_name=record.file_name,
                        file_size=record.file_size,
                        file_mtime_ns=record.file_mtime_ns,
                        file_hash=record.file_hash,
                        file_format=record.file_format,
                        width=record.width,
                        height=record.height,
                        capture_time=record.capture_time,
                        camera_model=record.camera_model,
                        lens_model=record.lens_model,
                        focal_length=record.focal_length,
                        aperture=record.aperture,
                        shutter_speed=record.shutter_speed,
                        iso=record.iso,
                        exposure_compensation=record.exposure_compensation,
                        orientation=record.orientation,
                        gps_lat=record.gps_lat,
                        gps_lon=record.gps_lon,
                        thumbnail_path=record.thumbnail_path,
                        thumbnail_status=record.thumbnail_status,
                        scan_status=record.scan_status,
                        scan_generation=scan_generation,
                        error_message=record.error_message,
                        pair_key=record.pair_key,
                        created_at=_now(),
                        updated_at=_now(),
                    )
                    session.add(row)
                else:
                    changed_on_disk = (
                        row.file_size != record.file_size
                        or row.file_mtime_ns != record.file_mtime_ns
                        or row.scan_status != record.scan_status
                    )
                    row.file_hash = record.file_hash
                    row.file_path = record.file_path
                    row.file_name = record.file_name
                    row.file_size = record.file_size
                    row.file_mtime_ns = record.file_mtime_ns
                    row.file_format = record.file_format
                    row.width = record.width
                    row.height = record.height
                    row.capture_time = record.capture_time
                    row.camera_model = record.camera_model
                    row.lens_model = record.lens_model
                    row.focal_length = record.focal_length
                    row.aperture = record.aperture
                    row.shutter_speed = record.shutter_speed
                    row.iso = record.iso
                    row.exposure_compensation = record.exposure_compensation
                    row.orientation = record.orientation
                    row.gps_lat = record.gps_lat
                    row.gps_lon = record.gps_lon
                    row.scan_status = record.scan_status
                    row.scan_generation = scan_generation
                    row.error_message = record.error_message
                    row.pair_key = record.pair_key
                    if changed_on_disk or row.thumbnail_status == "ERROR" or row.orientation in (3, 6, 8):
                        row.thumbnail_path = None
                        row.thumbnail_status = "PENDING"
                    if record.thumbnail_path:
                        row.thumbnail_path = record.thumbnail_path
                        row.thumbnail_status = record.thumbnail_status
                session.flush()
                result.append(_to_photo(row))
            return result

    def list_for_project(
        self,
        project_id: str,
        *,
        status: str | None = None,
        min_rating: int = 0,
        favorite_only: bool = False,
        color_label: str | None = None,
        name_query: str | None = None,
        since: str | None = None,
        sort: str = "capture_desc",
    ) -> list[PhotoRecord]:
        with self.db.session() as session:
            statement = (
                select(Photo, Selection, PhotoMetric)
                .outerjoin(Selection, Selection.photo_id == Photo.id)
                .outerjoin(PhotoMetric, PhotoMetric.photo_id == Photo.id)
                .where(Photo.project_id == project_id, Photo.scan_status != "REPLACED")
            )
            if status == "UNDECIDED":
                statement = statement.where(
                    or_(Selection.id.is_(None), Selection.status == "UNDECIDED")
                )
            elif status in {"SELECTED", "REJECTED"}:
                statement = statement.where(Selection.status == status)
            if min_rating > 0:
                statement = statement.where(Selection.rating >= min_rating)
            if favorite_only:
                statement = statement.where(Selection.is_favorite == 1)
            if color_label:
                statement = statement.where(Selection.color_label == color_label)
            if name_query:
                statement = statement.where(Photo.file_name.ilike(f"%{name_query}%"))
            if since:
                statement = statement.where(Photo.capture_time >= since)

            if sort == "capture_asc":
                statement = statement.order_by(
                    case((Photo.capture_time.is_(None), 1), else_=0),
                    Photo.capture_time.asc(),
                    Photo.file_name.asc(),
                )
            elif sort == "name_asc":
                statement = statement.order_by(Photo.file_name.asc())
            elif sort == "name_desc":
                statement = statement.order_by(Photo.file_name.desc())
            else:
                statement = statement.order_by(
                    case((Photo.capture_time.is_(None), 1), else_=0),
                    Photo.capture_time.desc(),
                    Photo.file_name.asc(),
                )
            rows = session.execute(statement).all()
            return [_to_photo(photo, selection, metric) for photo, selection, metric in rows]

    def get(self, photo_id: int) -> PhotoRecord | None:
        with self.db.session() as session:
            row = session.execute(
                select(Photo, Selection, PhotoMetric)
                .outerjoin(Selection, Selection.photo_id == Photo.id)
                .outerjoin(PhotoMetric, PhotoMetric.photo_id == Photo.id)
                .where(Photo.id == photo_id)
            ).first()
            if row is None:
                return None
            return _to_photo(row[0], row[1], row[2])

    def count(self, project_id: str) -> int:
        with self.db.session() as session:
            return int(
                session.scalar(
                    select(func.count(Photo.id)).where(Photo.project_id == project_id, Photo.scan_status != "REPLACED")
                )
                or 0
            )

    def set_thumbnail(self, photo_id: int, relative_path: str, status: str) -> None:
        with self.db.write_session() as session:
            photo = session.get(Photo, photo_id)
            if photo is None:
                return
            photo.thumbnail_path = relative_path
            photo.thumbnail_status = status
            photo.updated_at = _now()

    def delete_stale(self, project_id: str, scan_generation: int, formats=None) -> int:
        """Remove untouched rows, unless a human selection would be lost.

        A missing file with a human selection is retained as scan_status
        MISSING so choices survive a temporarily removed card. Files without
        selections are removed as before.
        """
        with self.db.write_session() as session:
            stale_ids = list(
                session.scalars(
                    select(Photo.id).where(
                        Photo.project_id == project_id,
                        Photo.scan_generation < scan_generation,
                        Photo.scan_status != "REPLACED",
                        Photo.file_format.in_(formats) if formats else True,
                    )
                ).all()
            )
            if not stale_ids:
                return 0
            protected = set(
                session.scalars(
                    select(Selection.photo_id).where(Selection.photo_id.in_(stale_ids))
                ).all()
            )
            if protected:
                session.execute(
                    update(Photo)
                    .where(Photo.id.in_(protected))
                    .values(
                        scan_status="MISSING",
                        scan_generation=scan_generation,
                        updated_at=_now(),
                    )
                )
            deletable = [photo_id for photo_id in stale_ids if photo_id not in protected]
            if deletable:
                session.execute(delete(Photo).where(Photo.id.in_(deletable)))
            return len(stale_ids)
