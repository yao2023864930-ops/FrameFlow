"""Qwen suggestions are isolated from SelectionService and human ratings."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import threading

from sqlalchemy import delete, select

from frameflow.ai.candidates import Frame, candidates, measure, preview
from frameflow.ai.qwen import (
    DETAIL, FLASH, LEGACY_VERSION, MAX_GROUP, PRICES, VERSION, FormatError, PickError, QwenClient,
    allowance, fee, parse_result, valid_scores,
)
from frameflow.ai.qwen_key import load_key
from frameflow.core.image.thumbnails import ThumbnailGenerator
from frameflow.core.models import PhotoRecord, ProjectRecord, photo_signature
from frameflow.core.storage.device import volume_identity
from frameflow.db.models import AIAnalysis, AIUsage, Photo

TASK = "QWEN_GROUP"
PROVIDER = "dashscope-beijing"


@dataclass(frozen=True)
class Options:
    model: str = FLASH
    budget: float = 0.5
    refine: bool = False
    scored: bool = True


@dataclass
class Summary:
    done: int = 0
    cached: int = 0
    requests: int = 0
    refined: int = 0
    skipped: int = 0
    invalid: int = 0
    unscored: int = 0
    cost: float = 0
    message: str = ""


def _digest(obj):
    return hashlib.sha256(json.dumps(obj, separators=(",", ":")).encode()).hexdigest()


def _chunks(items):
    # Balance the last two chunks to avoid one-frame comparisons.
    count = (len(items) + MAX_GROUP - 1) // MAX_GROUP
    for i in range(count):
        yield items[i * len(items) // count:(i + 1) * len(items) // count]


def _latest(db, project_id):
    with db.session() as session:
        rows = session.scalars(select(AIAnalysis).join(Photo, Photo.id == AIAnalysis.photo_id)
                               .where(Photo.project_id == project_id, AIAnalysis.task_type == TASK,
                                      AIAnalysis.status == "ANALYZED")
                               .order_by(AIAnalysis.analyzed_at.desc(), AIAnalysis.id.desc()))
        latest = {}
        for row in rows:
            if row.photo_id in latest:
                continue
            try:
                info = json.loads(row.result_json)
                if (info["grade"] in ("好", "一般", "差")
                        and info["version"] in (VERSION, LEGACY_VERSION)):
                    latest[row.photo_id] = info
            except (TypeError, ValueError, KeyError):
                continue
    return latest


def apply_picks(db, project_id: str, photos: list[PhotoRecord]):
    """Invalid or partially superseded groups cannot hide photos during filtering."""
    existing = _latest(db, project_id)
    active = {p.id: existing[p.id] for p in photos if p.id in existing
              and existing[p.id].get("source") == photo_signature(p)}
    for p in photos:
        result = active.get(p.id)
        if not result:
            p.pick = None
            continue
        members = [pid for pid in result["members"] if active.get(pid, {}).get("batch") == result["batch"]]
        if len(members) != len(result["members"]):
            # A partial clear invalidates the comparison, not the other photos' grades.
            result = dict(result, rank=0, mixed=True, members=members, incomplete=True)
        p.pick = result


def clear_picks(db, project_id: str, photo_ids: set[int]) -> int:
    """Remove all cached revisions of the requested picks in this project only."""
    if not project_id or not photo_ids:
        return 0
    targets = select(Photo.id).where(Photo.project_id == project_id, Photo.id.in_(photo_ids))
    # Remove all previous batches too, or _latest would reveal an older result.
    # Usage accounting, local analysis and human selection history are independent.
    with db.write_session() as session:
        removed = session.scalars(
            delete(AIAnalysis).where(AIAnalysis.task_type == TASK, AIAnalysis.photo_id.in_(targets))
            .returning(AIAnalysis.photo_id).execution_options(synchronize_session=False)
        )
        return len(set(removed))


class PickRun:
    def __init__(self, db, thumbnails, project: ProjectRecord, photos: list[PhotoRecord],
                 options: Options, *, client=None):
        self.db = db
        self.thumbnails = thumbnails
        self.project = project
        self.photos = list(photos)
        self.options = options
        self.version = VERSION if options.scored else LEGACY_VERSION
        self.cancelled = threading.Event()
        self.summary = Summary()
        self.client = client
        self.root = Path(project.source_path).resolve()
        self._review_left = max(2, len(photos) // 5)

    def _check(self):
        if self.cancelled.is_set():
            raise PickError("已取消，已完成的建议仍保留。")

    def run(self, progress=lambda *_: None):
        total = len(self.photos)
        try:
            if self.options.model not in PRICES or not 0 < self.options.budget <= 100:
                raise PickError("请选择支持的模型和有效预算。")
            if (not self.root.is_dir() or volume_identity(self.root).volume_id != self.project.source_volume_id
                    or any(p.project_id != self.project.id for p in self.photos)):
                raise PickError("照片来源变化，请重新扫描。")
            previous = _latest(self.db, self.project.id)
            frames = []
            for i, photo in enumerate(self.photos):
                self._check()
                progress(i, total, "本机检查曝光、清晰度与构图相似度")
                try:
                    frames.append(measure(photo, self.thumbnails, self.root))
                except Exception:
                    self.summary.skipped += 1
            groups = candidates(frames)
            singles = [g[0] for g in groups if len(g) == 1]
            jobs = [(g, False) for g in groups if len(g) > 1]
            jobs.extend((g, True) for g in _chunks(singles))
            failures = 0
            for group, independent in jobs:
                self._check()
                parts = [self.project.id, self.options.model, self.options.refine, independent,
                         [(photo_signature(f.photo), f.digest, f.hint) for f in group]]
                key = _digest([self.version, *parts])
                # Pausing learning can reuse already scored results without another request.
                accepted = [key] if self.options.scored else [key, _digest([VERSION, *parts])]
                if any(all(previous.get(f.photo.id, {}).get("batch") == candidate for f in group)
                       for candidate in accepted):
                    self.summary.cached += len(group)
                    results = previous
                else:
                    progress(self.summary.done, total, f"千问正在评估 {len(group)} 张 · 约 ¥{self.summary.cost:.4f}")
                    try:
                        results, mixed = self._compare_group(group, independent)
                    except FormatError:
                        self.summary.invalid += len(group)
                        failures += 1
                        if failures >= 2:
                            raise PickError("连续两组返回异常，已停止。请稍后重试或切换模型。")
                        continue
                    failures = 0
                    self._save(group, results, mixed, independent, key)
                if self.options.scored:
                    self.summary.unscored += sum(not valid_scores(results[f.photo.id].get("scores"))
                                                 for f in group)
                self.summary.done += len(group)
                progress(self.summary.done, total, f"含缓存 {self.summary.cached} 张 · 约 ¥{self.summary.cost:.4f}")
        except PickError as exc:
            self.summary.message = str(exc)
        except Exception:
            self.summary.message = "AI 任务中断，请检查照片、网络和本机存储。"
        finally:
            if self.client:
                self.client.close()
        return self.summary

    def _ask(self, group: list[Frame], independent: bool, *, detail=False):
        self._check()
        model = DETAIL if detail else self.options.model
        size = 1536 if detail else 768
        generator = ThumbnailGenerator(self.thumbnails.paths, size=size)
        try:
            images = []
            for f in group:
                self._check()
                images.append(preview(f, generator, self.root))
        except PickError:
            raise
        except Exception:
            raise PickError("无法安全读取照片，请检查存储卡并重新扫描。") from None
        _, reserve = allowance(model, images, scored=self.options.scored)
        if self.summary.cost + reserve > self.options.budget:
            if detail:
                return None
            raise PickError("剩余预算不足，已暂停。提高预算重试可复用已有结果。")
        if self.client is None:
            self.client = QwenClient(load_key(), scored=self.options.scored)
        self._check()
        self.summary.requests += 1
        receipt = self.client.compare(model, images, independent)
        amount = fee(model, receipt.inputs, receipt.outputs)
        self.summary.cost += amount
        with self.db.write_session() as session:
            session.add(AIUsage(project_id=self.project.id, provider=PROVIDER, model_name=model,
                                request_count=1, input_tokens=receipt.inputs, output_tokens=receipt.outputs,
                                estimated_cost=amount))
        if amount > reserve:
            raise PickError("实际用量超出预留，已停止后续请求。")
        result = parse_result(receipt.text, len(group), independent)
        return ({f.photo.id: dict(v.model_dump(), model=model, detail=detail)
                 for f, v in zip(group, result.photos)}, result.mixed and not independent)

    def _compare_group(self, group, independent):
        answers = {}
        mixed = False
        remaining = group
        while True:
            winners = []
            for part in _chunks(remaining):
                subset, uncertain = self._ask(part, independent)
                mixed |= uncertain
                answers.update(subset)
                winners.extend(f for f in part if subset[f.photo.id]["rank"])
            if independent or mixed or len(remaining) <= MAX_GROUP:
                break
            for f in remaining:
                answers[f.photo.id]["rank"] = 0
            remaining = winners

        if self.options.refine and not mixed and any(answers[f.photo.id]["review"] for f in remaining):
            review = [f for f in remaining if answers[f.photo.id]["review"] or answers[f.photo.id]["rank"]]
            if len(review) <= self._review_left and (independent or len(review) >= 2):
                try:
                    extra = self._ask(review, independent, detail=True)
                except FormatError:
                    # An unusable optional review never discards the valid first pass.
                    extra = None
                if extra:
                    refined, mixed = extra
                    answers.update(refined)
                    self.summary.refined += len(review)
                    self._review_left -= len(review)
        if mixed:
            for item in answers.values():
                item["rank"] = 0
        return answers, mixed

    def _save(self, group, results, mixed, independent, key):
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        members = [f.photo.id for f in group]
        with self.db.write_session() as session:
            for f in group:
                pid = f.photo.id
                cache = _digest([key, pid])
                item = results[pid]
                data = dict(item, batch=key, version=self.version, source=photo_signature(f.photo),
                            members=[pid] if independent else members, mixed=mixed)
                if not self.options.scored:
                    data.pop("scores", None)
                row = session.scalar(select(AIAnalysis).where(AIAnalysis.cache_key == cache))
                if row is None:
                    row = AIAnalysis(photo_id=pid, task_type=TASK, provider=PROVIDER, cache_key=cache,
                                     preview_hash=f.digest, prompt_version=self.version, rules_version=self.version)
                    session.add(row)
                row.model_name = item["model"]
                row.status = "ANALYZED"
                row.recommendation = {"好": "KEEP", "一般": "REVIEW", "差": "REJECT"}[item["grade"]]
                row.reasoning = item["reason"]
                row.result_json = json.dumps(data, ensure_ascii=False)
                row.analyzed_at = now
