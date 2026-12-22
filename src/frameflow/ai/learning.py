"""Local pairwise rankings. No image I/O, cloud client, or writes to the catalogue."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from itertools import combinations
import json

import numpy as np
from sqlalchemy import func, select

from frameflow.ai.picks import TASK
from frameflow.ai.qwen import VERSION, valid_scores
from frameflow.core.models import photo_signature
from frameflow.db.models import AIAnalysis, Photo, RatingOrigin, Selection, SelectionHistory

# In DIMENSIONS order. These are weights for the local adjustment only.
BASE = (.20, .15, .20, .15, .10, .10, .10)
MIN_GROUPS = 8
FULL_GROUPS = 32


@dataclass(frozen=True, slots=True)
class Profile:
    manual: int = 0
    groups: int = 0
    pairs: int = 0
    projects: int = 0
    learned: tuple[float, ...] = BASE
    has_history: bool = False

    @property
    def ready(self):
        return self.groups >= MIN_GROUPS

    def weights(self, strength: int) -> tuple[float, ...]:
        if not self.ready or not strength:
            return BASE
        factor = min(1, self.groups / FULL_GROUPS) * min(100, max(0, strength)) / 100
        return tuple(base + (trained - base) * factor for base, trained in zip(BASE, self.learned))


def _manual_ratings(session):
    # Take the most recent active rating FIRST. Looking up the last manual event
    # instead would turn a later auto-fill, clear, or paused rating into feedback.
    history = SelectionHistory
    last = (select(func.max(history.id).label("event"))
            .where(history.undone == 0, history.action == "rating")
            .group_by(history.photo_id).subquery())
    rows = session.execute(
        select(Photo.id, Photo.project_id, Photo.file_hash, Photo.file_size, Photo.file_mtime_ns,
               Selection.rating, RatingOrigin.signature)
        .join(Selection, Selection.photo_id == Photo.id)
        .join(history, history.photo_id == Photo.id)
        .join(last, last.c.event == history.id)
        .join(RatingOrigin, RatingOrigin.history_id == history.id)
        .where(RatingOrigin.source == "manual", RatingOrigin.eligible == 1,
               Selection.rating == history.new_rating, Selection.rating.between(1, 5),
               Photo.scan_status.not_in(("REPLACED", "MISSING")))
    )
    return {r.id: (r.project_id, r.rating) for r in rows if r.signature == photo_signature(r)}


def _examples(session, manual):
    projects = {project for project, _ in manual.values()}
    if len(manual) < 2:
        return
    # Read only local score vectors. Do not reopen the SD card or keep a second
    # copy of AI data. Removing a result therefore also withdraws its comparison.
    rows = session.execute(
        select(Photo.id, Photo.project_id, Photo.file_hash, Photo.file_size, Photo.file_mtime_ns,
               AIAnalysis.result_json)
        .join(AIAnalysis, AIAnalysis.photo_id == Photo.id)
        .where(Photo.project_id.in_(projects), Photo.scan_status.not_in(("REPLACED", "MISSING")),
               AIAnalysis.task_type == TASK, AIAnalysis.status == "ANALYZED")
        .order_by(AIAnalysis.analyzed_at.desc(), AIAnalysis.id.desc())
    )
    seen = set()
    groups = defaultdict(dict)
    for row in rows:
        if row.id in seen:
            continue
        seen.add(row.id)
        try:
            pick = json.loads(row.result_json)
            if (pick["version"] != VERSION or pick["source"] != photo_signature(row)
                    or pick["mixed"] or len(pick["members"]) < 2
                    or not isinstance(pick["batch"], str) or not valid_scores(pick.get("scores"))):
                continue
            members = frozenset(pick["members"])
            if row.id not in members or len(members) != len(pick["members"]):
                continue
            groups[row.project_id, pick["batch"], members][row.id] = pick
        except (ValueError, KeyError, TypeError):
            continue
    for (project, _, members), picks in groups.items():
        if members != picks.keys():
            continue
        rated = sorted((manual[pid][1], pid) for pid in members
                       if pid in manual and not picks[pid].get("review"))
        # Keep the cost bounded for very long bursts, sampling across all levels.
        if len(rated) > 16:
            rated = [rated[i * (len(rated) - 1) // 15] for i in range(16)]
        pairs = []
        for (lo, a), (hi, b) in combinations(rated, 2):
            if hi == lo:
                continue
            # Missing face/interaction scores contribute no evidence for either photo.
            delta = [y - x if x is not None and y is not None else 0
                     for x, y in zip(picks[a]["scores"], picks[b]["scores"])]
            if max(map(abs, delta)) >= 3:
                pairs.append((delta, hi - lo))
        if pairs:
            yield project, pairs


def fit(examples, manual: int) -> Profile:
    """Regularized pairwise logistic loss. Each burst has one vote in total."""
    deltas, votes = [], []
    projects = set()
    groups = 0
    for project, pairs in examples:
        groups += 1
        projects.add(project)
        total = sum(gap for _, gap in pairs)
        for delta, gap in pairs:
            deltas.append(delta)
            votes.append(gap / total)
    stats = Profile(manual, groups, len(deltas), len(projects))
    if not stats.ready:
        return stats
    # Learn a *change* from zero. Equal opposite comparisons then cancel exactly,
    # even when the basis weights for the two features differ.
    x = np.clip(np.asarray(deltas, dtype=float) / 20, -2, 2)
    share = np.asarray(votes, dtype=float) / groups
    prior = np.asarray(BASE)
    change = np.zeros_like(prior)
    for _ in range(24):
        miss = 1 / (1 + np.exp(x @ change))
        gradient = x.T @ (miss * share) - 1.5 * change
        change = np.clip(change + .16 * gradient, .025 - prior, .50 - prior)
    w = prior + change
    learned = tuple(float(v) for v in w / w.sum())
    return Profile(manual, groups, len(deltas), len(projects), learned)


def load_profile(db) -> Profile:
    with db.session() as session:
        # One consistent SQLite snapshot even if a rating is undone concurrently.
        session.connection().exec_driver_sql("BEGIN")
        if session.scalar(select(RatingOrigin.history_id).where(RatingOrigin.eligible == 1).limit(1)) is None:
            return Profile()
        manual = _manual_ratings(session)
        samples = list(_examples(session, manual))
    return replace(fit(samples, len(manual)), has_history=True)


def _can_promote(p):
    return (not p.get("review") and p["grade"] != "差"
            and p["scores"][0] >= 45 and p["scores"][1] >= 35)


def personalize(photos, profile: Profile, strength: int) -> int:
    """Recompute from the raw recommendation, never from a previous local ordering."""
    for photo in photos:
        if photo.pick and "original_rank" in photo.pick:
            photo.pick = dict(photo.pick)
            photo.pick["rank"] = photo.pick.pop("original_rank")
    weights = profile.weights(strength)
    if weights == BASE:
        return 0
    shift = [a - b for a, b in zip(weights, BASE)]
    batches = defaultdict(list)
    for photo in photos:
        pick = photo.pick
        if (pick and not pick["mixed"] and len(pick["members"]) > 1
                and pick["version"] == VERSION and valid_scores(pick.get("scores"))):
            batches[pick["batch"]].append(photo)
    changed = 0
    for group in batches.values():
        ids = {p.id for p in group}
        if any(ids != set(p.pick["members"]) for p in group):
            continue
        winners = sorted((p for p in group if p.pick["rank"]), key=lambda p: p.pick["rank"])
        if (not winners or [p.pick["rank"] for p in winners] not in ([1], [1, 2])
                or any(not _can_promote(p.pick) for p in winners)):
            continue
        candidates = [p for p in group if _can_promote(p.pick)]
        first = winners[0].pick

        def score(photo):
            pick = photo.pick
            # Compare to the original winner. Ties and small margins stay with Qwen.
            delta = sum(d * (a - b) for d, a, b in zip(shift, pick["scores"], first["scores"])
                        if a is not None and b is not None)
            penalty = 1.25 if (not pick["rank"] and pick["grade"] == "一般"
                               and first["grade"] == "好") else 0
            return delta + (0, 1.25, .60)[pick["rank"]] - penalty

        ranked = sorted(candidates, key=lambda p: (-score(p), p.pick["rank"] or 3, p.id))
        ranks = {p.id: index + 1 for index, p in enumerate(ranked[:len(winners)])}
        if all(p.pick["rank"] == ranks.get(p.id, 0) for p in winners):
            continue
        changed += 1
        for photo in group:
            rank = ranks.get(photo.id, 0)
            old = photo.pick["rank"]
            if rank != old:
                photo.pick = dict(photo.pick, original_rank=old, rank=rank)
    return changed
