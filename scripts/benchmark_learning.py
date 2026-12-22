"""Repeatable local feedback benchmark. Uses no photos, credentials or network."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import median
import tempfile
from time import perf_counter
from types import SimpleNamespace

from sqlalchemy import select

from frameflow.ai.learning import load_profile, personalize
from frameflow.ai.picks import TASK, apply_picks
from frameflow.ai.qwen import VERSION
from frameflow.core.models import photo_signature
from frameflow.core.selection.service import SelectionService
from frameflow.db.models import AIAnalysis, Photo, Project
from frameflow.db.session import Database


def build(db, count):
    with db.write_session() as session:
        session.add(Project(id="demo", name="Synthetic", source_path="unused"))
        session.flush()
        shots = [dict(id=i, project_id="demo", file_name=f"test-{i}.NEF",
                      relative_path=f"test-{i}.NEF", file_path=f"test-{i}.NEF",
                      file_hash=f"{i:064x}", file_size=1000+i, file_mtime_ns=i, file_format="NEF")
                 for i in range(1, count+1)]
        session.execute(Photo.__table__.insert(), shots)
        responses = []
        for item in shots:
            pid = item["id"]
            first = (pid - 1) // 2 * 2 + 1
            vector = [92, 80, 92, 68, 45, 80, 75] if pid == first else [87, 81, 65, 93, 89, 75, 83]
            result = dict(id=(pid-first+1), reason="sample", grade="好", model="fixture", mixed=False,
                          version=VERSION, batch=str(first), members=[first, first+1], review=False,
                          scores=vector, rank=int(pid == first), source=photo_signature(SimpleNamespace(**item)))
            responses.append(dict(photo_id=pid, task_type=TASK, provider="offline", model_name="fixture",
                                  prompt_version=VERSION, rules_version=VERSION, preview_hash="demo",
                                  cache_key=f"{pid:064x}", status="ANALYZED", result_json=json.dumps(result)))
        session.execute(AIAnalysis.__table__.insert(), responses)
    SelectionService(db).set_rating(list(range(1, count+1, 2)), 2)
    SelectionService(db).set_rating(list(range(2, count+1, 2)), 5)


def benchmark(count, repeats):
    with tempfile.TemporaryDirectory(prefix="frameflow-benchmark-") as directory:
        db = Database(Path(directory) / "demo.db")
        try:
            db.create_schema()
            build(db, count)
            with db.session() as session:
                rows = session.scalars(select(Photo).order_by(Photo.id)).all()
            apply_picks(db, "demo", rows)
            build_ms, rank_ms = [], []
            for _ in range(repeats):
                t0 = perf_counter()
                profile = load_profile(db)
                t1 = perf_counter()
                changed = personalize(rows, profile, 65)
                t2 = perf_counter()
                assert profile.groups == count // 2 and changed == count // 2
                build_ms.append((t1 - t0)*1000)
                rank_ms.append((t2 - t1)*1000)
            print(f"{count} records, {profile.groups} synthetic pairs, {repeats} repeats")
            print(f"Median profile {median(build_ms):.1f} ms, local ordering {median(rank_ms):.1f} ms")
        finally:
            db.dispose()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--photos", type=int, default=2000)
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args()
    if not 16 <= args.photos <= 20000 or args.photos % 2 or not 1 <= args.repeat <= 100:
        parser.error("Use an even photo count from 16 through 20000 and 1–100 repeats")
    benchmark(args.photos, args.repeat)
