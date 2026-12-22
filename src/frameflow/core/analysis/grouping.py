from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path

from sqlalchemy import delete, select

from frameflow.core.analysis.hashing import hamming_distance, similarity_from_distance
from frameflow.core.models import GroupMemberRecord, GroupRecord
from frameflow.db.models import Photo, PhotoGroup, PhotoGroupMember, PhotoMetric
from frameflow.db.session import Database


GROUP_LABELS = {"DUPLICATE": "重复", "BURST": "连拍", "SIMILAR": "相似", "MIXED": "合并"}


class _UnionFind:
    def __init__(self, size: int):
        self.parent = list(range(size))

    def find(self, index: int) -> int:
        while self.parent[index] != index:
            self.parent[index] = self.parent[self.parent[index]]
            index = self.parent[index]
        return index

    def union(self, left: int, right: int) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root != right_root:
            self.parent[right_root] = left_root

    def clusters(self) -> list[list[int]]:
        groups: dict[int, list[int]] = defaultdict(list)
        for index in range(len(self.parent)):
            groups[self.find(index)].append(index)
        return [members for members in groups.values() if len(members) > 1]


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _candidate_groups(rows: list[tuple[Photo, PhotoMetric]]) -> list[tuple[str, list[int], float]]:
    if len(rows) < 2:
        return []

    photos = [row[0] for row in rows]
    metrics = {photo.id: metric for photo, metric in rows}
    phash = {photo.id: metrics[photo.id].phash for photo in photos}
    dhash = {photo.id: metrics[photo.id].dhash for photo in photos}
    used: set[int] = set()
    groups: list[tuple[str, list[int], float]] = []

    # Near-duplicates: perceptual hashes + aspect ratio. No time window:
    # copies and exports can carry different timestamps.
    union = _UnionFind(len(photos))
    for left in range(len(photos)):
        for right in range(left + 1, len(photos)):
            left_photo = photos[left]
            right_photo = photos[right]
            ph_distance = hamming_distance(phash[left_photo.id], phash[right_photo.id])
            dh_distance = hamming_distance(dhash[left_photo.id], dhash[right_photo.id])
            left_ratio = left_photo.width / left_photo.height if left_photo.width and left_photo.height else None
            right_ratio = right_photo.width / right_photo.height if right_photo.width and right_photo.height else None
            if left_ratio and right_ratio and abs(left_ratio - right_ratio) > 0.08:
                continue
            same_stem = (
                Path(left_photo.relative_path).with_suffix("").as_posix().casefold()
                == Path(right_photo.relative_path).with_suffix("").as_posix().casefold()
            )
            left_time = _parse_time(left_photo.capture_time)
            right_time = _parse_time(right_photo.capture_time)
            time_gap = (
                abs((left_time - right_time).total_seconds())
                if left_time and right_time
                else 9999.0
            )
            exact_near = ph_distance <= 2 and dh_distance <= 3
            # RAW+JPEG companions share a stem; true copies are usually
            # separated in time. Consecutive same-scene frames are left to
            # the BURST stage rather than mislabeled as duplicates.
            if same_stem or (exact_near and time_gap >= 15):
                union.union(left, right)

    for cluster in union.clusters():
        ids = [photos[index].id for index in cluster]
        if len(ids) < 2 or any(photo_id in used for photo_id in ids):
            continue
        base = phash[ids[0]]
        similarity = sum(
            similarity_from_distance(hamming_distance(base, phash[photo_id])) for photo_id in ids[1:]
        ) / (len(ids) - 1)
        groups.append(("DUPLICATE", ids, similarity))
        used.update(ids)

    timed = [
        photo
        for photo in photos
        if photo.id not in used and _parse_time(photo.capture_time) is not None
    ]
    timed.sort(key=lambda photo: (_parse_time(photo.capture_time), photo.file_name))

    def consecutive_groups(max_gap: float, max_hash_distance: int, group_type: str) -> None:
        current: list[Photo] = []
        for photo in timed:
            if photo.id in used:
                continue
            if not current:
                current = [photo]
                continue
            previous = current[-1]
            previous_time = _parse_time(previous.capture_time)
            current_time = _parse_time(photo.capture_time)
            gap = (current_time - previous_time).total_seconds() if previous_time and current_time else 9999
            same_camera = (previous.camera_model or "") == (photo.camera_model or "")
            visual_ok = hamming_distance(phash[previous.id], phash[photo.id]) <= max_hash_distance
            if gap <= max_gap and same_camera and visual_ok:
                current.append(photo)
            else:
                if len(current) > 1:
                    ids = [member.id for member in current]
                    similarity = sum(
                        similarity_from_distance(hamming_distance(phash[ids[0]], phash[photo_id]))
                        for photo_id in ids[1:]
                    ) / (len(ids) - 1)
                    groups.append((group_type, ids, similarity))
                    used.update(ids)
                current = [photo]
        if len(current) > 1:
            ids = [member.id for member in current]
            similarity = sum(
                similarity_from_distance(hamming_distance(phash[ids[0]], phash[photo_id]))
                for photo_id in ids[1:]
            ) / (len(ids) - 1)
            groups.append((group_type, ids, similarity))
            used.update(ids)

    consecutive_groups(3.0, 28, "BURST")
    consecutive_groups(90.0, 16, "SIMILAR")
    return groups


class GroupService:
    def __init__(self, database: Database):
        self.db = database

    def rebuild(self, project_id: str) -> int:
        with self.db.write_session() as session:
            auto_ids = list(
                session.scalars(
                    select(PhotoGroup.id).where(
                        PhotoGroup.project_id == project_id,
                        PhotoGroup.user_modified == 0,
                    )
                ).all()
            )
            if auto_ids:
                session.execute(delete(PhotoGroup).where(PhotoGroup.id.in_(auto_ids)))

            rows = session.execute(
                select(Photo, PhotoMetric)
                .join(PhotoMetric, PhotoMetric.photo_id == Photo.id)
                .where(Photo.project_id == project_id)
            ).all()
            created = 0
            for group_type, photo_ids, similarity in _candidate_groups(list(rows)):
                name = f"{GROUP_LABELS.get(group_type, group_type)} {len(photo_ids)} 张"
                group = PhotoGroup(
                    project_id=project_id,
                    group_type=group_type,
                    group_name=name,
                    similarity_score=float(similarity),
                    algorithm_version="local-v1",
                    user_modified=0,
                )
                session.add(group)
                session.flush()
                for photo_id in photo_ids:
                    session.add(
                        PhotoGroupMember(
                            group_id=group.id,
                            photo_id=photo_id,
                            similarity_score=float(similarity),
                            is_ai_recommended=0,
                            user_removed=0,
                        )
                    )
                created += 1
            session.flush()
            return created

    def list_groups(self, project_id: str) -> list[GroupRecord]:
        with self.db.session() as session:
            groups = session.scalars(
                select(PhotoGroup)
                .where(PhotoGroup.project_id == project_id)
                .order_by(PhotoGroup.user_modified.desc(), PhotoGroup.id.asc())
            ).all()
            result: list[GroupRecord] = []
            for group in groups:
                member_rows = session.execute(
                    select(PhotoGroupMember, Photo)
                    .join(Photo, Photo.id == PhotoGroupMember.photo_id)
                    .where(PhotoGroupMember.group_id == group.id)
                    .order_by(Photo.file_name.asc())
                ).all()
                members = [
                    GroupMemberRecord(
                        photo_id=photo.id,
                        file_name=photo.file_name,
                        relative_path=photo.relative_path,
                        thumbnail_path=photo.thumbnail_path,
                        similarity_score=member.similarity_score,
                        is_ai_recommended=bool(member.is_ai_recommended),
                    )
                    for member, photo in member_rows
                ]
                result.append(
                    GroupRecord(
                        id=group.id,
                        project_id=group.project_id,
                        group_type=group.group_type,
                        group_name=group.group_name,
                        similarity_score=group.similarity_score,
                        user_modified=bool(group.user_modified),
                        members=members,
                    )
                )
            return result

    def group_map(self, project_id: str) -> dict[int, tuple[int, str, int]]:
        mapping: dict[int, tuple[int, str, int]] = {}
        for group in self.list_groups(project_id):
            for member in group.members:
                mapping.setdefault(
                    member.photo_id, (group.id, group.group_type, len(group.members))
                )
        return mapping

    def merge_groups(self, group_ids: list[int]) -> int | None:
        ids = sorted({int(value) for value in group_ids})
        if len(ids) < 2:
            return ids[0] if ids else None
        with self.db.write_session() as session:
            groups = list(
                session.scalars(select(PhotoGroup).where(PhotoGroup.id.in_(ids))).all()
            )
            if len(groups) < 2:
                return None
            project_id = groups[0].project_id
            members: dict[int, PhotoGroupMember] = {}
            for group in groups:
                for member in group.members:
                    members.setdefault(member.photo_id, member)
            for group in groups:
                session.delete(group)
            session.flush()
            merged = PhotoGroup(
                project_id=project_id,
                group_type="MIXED",
                group_name=f"合并组 · {len(members)} 张",
                similarity_score=0.0,
                algorithm_version="local-v1",
                user_modified=1,
            )
            session.add(merged)
            session.flush()
            for photo_id in members:
                session.add(
                    PhotoGroupMember(
                        group_id=merged.id,
                        photo_id=photo_id,
                        similarity_score=0.0,
                        is_ai_recommended=0,
                        user_removed=0,
                    )
                )
            return merged.id

    def split_group(self, group_id: int, photo_ids: list[int]) -> int | None:
        selected = {int(value) for value in photo_ids}
        if not selected:
            return None
        with self.db.write_session() as session:
            group = session.get(PhotoGroup, group_id)
            if group is None:
                return None
            members = [member for member in group.members if member.photo_id in selected]
            if not members:
                return None
            remaining = [member for member in group.members if member.photo_id not in selected]
            for member in members:
                session.delete(member)
            if not remaining:
                session.delete(group)
                session.flush()
                new_group = PhotoGroup(
                    project_id=group.project_id,
                    group_type=group.group_type,
                    group_name=f"拆分组 · {len(members)} 张",
                    similarity_score=0.0,
                    algorithm_version=group.algorithm_version,
                    user_modified=1,
                )
                session.add(new_group)
                session.flush()
                for member in members:
                    session.add(
                        PhotoGroupMember(
                            group_id=new_group.id,
                            photo_id=member.photo_id,
                            similarity_score=member.similarity_score,
                            is_ai_recommended=0,
                            user_removed=0,
                        )
                    )
                return new_group.id
            group.user_modified = 1
            group.group_name = f"拆分组 · {len(remaining)} 张"
            new_group = PhotoGroup(
                project_id=group.project_id,
                group_type=group.group_type,
                group_name=f"拆分组 · {len(members)} 张",
                similarity_score=0.0,
                algorithm_version=group.algorithm_version,
                user_modified=1,
            )
            session.add(new_group)
            session.flush()
            for member in members:
                session.add(
                    PhotoGroupMember(
                        group_id=new_group.id,
                        photo_id=member.photo_id,
                        similarity_score=member.similarity_score,
                        is_ai_recommended=0,
                        user_removed=0,
                    )
                )
            return new_group.id

    def remove_members(self, group_id: int, photo_ids: list[int]) -> int:
        selected = {int(value) for value in photo_ids}
        if not selected:
            return 0
        with self.db.write_session() as session:
            group = session.get(PhotoGroup, group_id)
            if group is None:
                return 0
            removed = 0
            for member in list(group.members):
                if member.photo_id in selected:
                    session.delete(member)
                    removed += 1
            group.user_modified = 1
            session.flush()
            if not group.members:
                session.delete(group)
            return removed
