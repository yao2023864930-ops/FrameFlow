from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select, text, update

from frameflow.core.models import SelectionCounts, SelectionRecord, photo_signature
from frameflow.db.models import Photo, Project, RatingOrigin, Selection, SelectionHistory
from frameflow.db.session import Database


VALID_STATUSES = frozenset({"UNDECIDED", "SELECTED", "REJECTED"})
VALID_COLORS = frozenset({"RED", "YELLOW", "GREEN", "BLUE", "PURPLE"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _to_record(selection: Selection) -> SelectionRecord:
    return SelectionRecord(
        photo_id=selection.photo_id,
        status=selection.status,
        rating=selection.rating,
        color_label=selection.color_label,
        is_favorite=bool(selection.is_favorite),
        updated_at=selection.updated_at,
    )


class SelectionService:
    """Human-only selection writes.

    Deliberately has no AI-facing methods and is not imported by the AI
    layer. Every mutation is recorded in selection_history and can be undone.
    """

    def __init__(self, database: Database):
        self.db = database

    def get(self, photo_id: int) -> SelectionRecord:
        with self.db.session() as session:
            selection = session.scalar(
                select(Selection).where(Selection.photo_id == photo_id)
            )
            return _to_record(selection) if selection else SelectionRecord(photo_id=photo_id)

    def set_status(self, photo_ids: list[int], status: str) -> int:
        if status not in VALID_STATUSES:
            raise ValueError(f"invalid selection status: {status}")
        return self._apply(photo_ids, "status", status)

    def set_rating(self, photo_ids: list[int], rating: int, *, learn: bool = True) -> int:
        rating = int(rating)
        if not 0 <= rating <= 5:
            raise ValueError("rating must be between 0 and 5")
        return self._apply(photo_ids, "rating", rating, learn=learn)

    def fill_unrated(self, project_id: str, ratings: dict[int, int]) -> int:
        """Apply one user-confirmed batch of potentially different ratings."""
        if not project_id or any(
            type(pid) is not int or pid < 1 or type(stars) is not int or not 1 <= stars <= 5
            for pid, stars in ratings.items()
        ):
            raise ValueError("invalid project or ratings")
        return self._apply(list(ratings), "rating", None, project_id=project_id, fill=dict(ratings))

    def set_favorite(self, photo_ids: list[int], favorite: bool) -> int:
        return self._apply(photo_ids, "favorite", bool(favorite))

    def reset_learning(self) -> None:
        """Exclude all existing events, even those that a later undo could restore."""
        with self.db.write_session() as session:
            session.execute(update(RatingOrigin).where(RatingOrigin.eligible == 1).values(eligible=0))

    def set_color(self, photo_ids: list[int], color: str | None) -> int:
        if color is not None and color not in VALID_COLORS:
            raise ValueError(f"invalid color label: {color}")
        return self._apply(photo_ids, "color", color)

    def _apply(self, photo_ids: list[int], field: str, value, *,
               project_id: str | None = None, fill: dict[int, int] | None = None,
               learn: bool = False) -> int:
        ids = sorted({int(photo_id) for photo_id in photo_ids if int(photo_id) > 0})
        if not ids:
            return 0
        with self.db.write_session() as session:
            query = select(Photo).where(Photo.id.in_(ids))
            if fill is not None:
                # A second window may have rated a photo while the preview was open.
                # Take the SQLite write lock before re-reading the ratings.
                session.execute(text("BEGIN IMMEDIATE"))
                query = query.where(Photo.project_id == project_id,
                                    Photo.scan_status.not_in(("MISSING", "REPLACED")))
            photos = session.scalars(query).all()
            if not photos:
                return 0
            project_ids = {photo.project_id for photo in photos}
            existing = {
                selection.photo_id: selection
                for selection in session.scalars(
                    select(Selection).where(Selection.photo_id.in_(ids))
                ).all()
            }
            if fill is not None:
                photos = [p for p in photos if p.id not in existing or existing[p.id].rating == 0]
                if not photos:
                    return 0
            batch_id = str(uuid.uuid4())
            timestamp = _now()
            rating_events = []

            for photo in photos:
                selection = existing.get(photo.id)
                was_created = selection is None
                if selection is None:
                    selection = Selection(
                        photo_id=photo.id,
                        status="UNDECIDED",
                        rating=0,
                        color_label=None,
                        is_favorite=0,
                        updated_at=timestamp,
                    )
                    session.add(selection)

                old_status = selection.status
                old_rating = selection.rating
                old_color = selection.color_label
                old_favorite = int(selection.is_favorite)

                if field == "status":
                    selection.status = value
                elif field == "rating":
                    selection.rating = fill[photo.id] if fill is not None else value
                elif field == "favorite":
                    selection.is_favorite = 1 if value else 0
                elif field == "color":
                    selection.color_label = value
                selection.updated_at = timestamp

                history = SelectionHistory(
                    batch_id=batch_id,
                    photo_id=photo.id,
                    action=field,
                    old_status=old_status,
                    new_status=selection.status,
                    old_rating=old_rating,
                    new_rating=selection.rating,
                    old_color=old_color,
                    new_color=selection.color_label,
                    old_favorite=old_favorite,
                    new_favorite=int(selection.is_favorite),
                    was_created=1 if was_created else 0,
                    undone=0,
                    created_at=timestamp,
                )
                session.add(history)
                if field == "rating":
                    rating_events.append((history, photo))

            session.flush()
            # Record provenance atomically, keeping the old history schema and undo semantics.
            session.add_all(RatingOrigin(
                history_id=entry.id,
                source="manual" if fill is None else "auto",
                eligible=int(learn and fill is None and entry.new_rating > 0),
                signature=photo_signature(photo),
            ) for entry, photo in rating_events)
            self._recalc_counts(session, project_ids)
            return len(photos)

    def undo_last(self, project_id: str | None = None, *, ratings_only: bool = False) -> int:
        with self.db.write_session() as session:
            query = select(SelectionHistory).where(SelectionHistory.undone == 0)
            if project_id is not None:
                query = query.join(Photo, Photo.id == SelectionHistory.photo_id).where(
                    Photo.project_id == project_id, Photo.scan_status != "REPLACED"
                )
            if ratings_only:
                query = query.where(SelectionHistory.action == "rating")
            latest = session.scalar(query.order_by(SelectionHistory.id.desc()).limit(1))
            if latest is None:
                return 0
            rows = session.scalars(
                query.where(
                    SelectionHistory.batch_id == latest.batch_id,
                    SelectionHistory.undone == 0,
                )
                .order_by(SelectionHistory.id.desc())
            ).all()
            project_ids: set[str] = set()
            for row in rows:
                photo = session.get(Photo, row.photo_id)
                if photo is None:
                    row.undone = 1
                    continue
                project_ids.add(photo.project_id)
                selection = session.scalar(
                    select(Selection).where(Selection.photo_id == row.photo_id)
                )
                if ratings_only and selection is not None:
                    selection.rating = row.old_rating
                    selection.updated_at = _now()
                elif row.was_created:
                    if selection is not None:
                        session.delete(selection)
                else:
                    if selection is None:
                        selection = Selection(photo_id=row.photo_id)
                        session.add(selection)
                    selection.status = row.old_status
                    selection.rating = row.old_rating
                    selection.color_label = row.old_color
                    selection.is_favorite = row.old_favorite
                    selection.updated_at = _now()
                row.undone = 1
            session.flush()
            self._recalc_counts(session, project_ids)
            return len(rows)

    def counts(self, project_id: str) -> SelectionCounts:
        with self.db.session() as session:
            total = int(
                session.scalar(
                    select(func.count(Photo.id)).where(Photo.project_id == project_id)
                )
                or 0
            )
            rows = session.execute(
                select(Selection.status, func.count(Selection.id))
                .join(Photo, Photo.id == Selection.photo_id)
                .where(Photo.project_id == project_id)
                .group_by(Selection.status)
            ).all()
            status_counts = {status: int(count) for status, count in rows}
            favorites = int(
                session.scalar(
                    select(func.count(Selection.id))
                    .join(Photo, Photo.id == Selection.photo_id)
                    .where(Photo.project_id == project_id, Selection.is_favorite == 1)
                )
                or 0
            )
        selected = status_counts.get("SELECTED", 0)
        rejected = status_counts.get("REJECTED", 0)
        return SelectionCounts(
            total=total,
            selected=selected,
            rejected=rejected,
            undecided=max(0, total - selected - rejected),
            favorites=favorites,
        )

    @staticmethod
    def _recalc_counts(session, project_ids: set[str]) -> None:
        for project_id in project_ids:
            total = int(
                session.scalar(
                    select(func.count(Photo.id)).where(Photo.project_id == project_id)
                )
                or 0
            )
            selected = int(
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
            project = session.get(Project, project_id)
            if project is not None:
                project.photo_count = total
                project.selected_count = selected
                project.updated_at = _now()
