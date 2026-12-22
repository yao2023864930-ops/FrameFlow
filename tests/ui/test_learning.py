"""Offline catalogue, settings, version compatibility and feedback regressions."""
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox
from sqlalchemy import delete, select

from frameflow.ai.learning import MIN_GROUPS, load_profile
from frameflow.ai.picks import Options, PickRun, apply_picks, clear_picks
from frameflow.ai.qwen import FLASH, LEGACY_VERSION, QwenClient, Receipt, VERSION
from frameflow.core.storage.device import volume_identity
from frameflow.db.models import AIAnalysis, AIUsage, Photo, RatingOrigin, SelectionHistory
from frameflow.ui.dialogs.pick_dialog import PickDialog
from frameflow.ui.dialogs.settings_dialog import SettingsDialog
from frameflow.ui.main_window import MainWindow
from frameflow.ui.preferences import Preferences
from tests.helpers import make_jpeg, source_snapshot
from tests.ui.test_main_window import make_context

A = [91, 83, 95, 65, 45, 88, 76]
B = [87, 83, 68, 90, 95, 81, 86]


def seed(ctx, folder, n=1, *, rate=False):
    for i in range(2*n):
        make_jpeg(folder / f"test-{i:03}.jpg", size=(320, 212))
    vol = volume_identity(folder)
    project = ctx.projects.create(folder.name, folder, vol.volume_id, vol.relative_root)
    ctx.scan_service.scan(project.id, folder, False)
    rows = ctx.photos.list_for_project(project.id, sort="capture_asc")
    run = PickRun(ctx.database, ctx.thumbnail_generator, project, rows, Options())
    for i in range(0, len(rows), 2):
        l, r = rows[i:i+2]
        results = {p.id: dict(model=FLASH, reason="合成测试", grade="好", scores=scores, rank=rank,
                              review=False, detail=False) for p, rank, scores in [(l, 1, A), (r, 0, B)]}
        group = [SimpleNamespace(photo=p, digest="fixture") for p in (l, r)]
        run._save(group, results, False, False, f"{project.id}-{i}")
    if rate:
        ctx.selections.set_rating([p.id for p in rows[::2]], 2)
        ctx.selections.set_rating([p.id for p in rows[1::2]], 5)
    return project, rows


@pytest.fixture
def catalogue(tmp_path, qapp):
    ctx, db = make_context(tmp_path)
    yield ctx
    db.dispose()


def test_origin_and_undo_follow_actual_rating_not_an_older_manual_event(catalogue, tmp_path):
    ctx = catalogue
    project, rows = seed(ctx, tmp_path / "photos")
    a, b = (p.id for p in rows)
    db, sel = ctx.database, ctx.selections
    assert not load_profile(db).manual
    sel.set_rating([a], 2)
    sel.fill_unrated(project.id, {a: 4, b: 5})
    assert load_profile(db).manual == 1 and not load_profile(db).groups
    with db.session() as session:
        events = session.scalars(select(RatingOrigin).order_by(RatingOrigin.history_id)).all()
        assert [(e.source, e.eligible) for e in events] == [("manual", 1), ("auto", 0)]
    sel.set_rating([b], 4)
    assert load_profile(db).groups == 1
    sel.set_rating([b], 2)
    assert not load_profile(db).groups  # equal stars
    sel.undo_last(project.id, ratings_only=True)
    assert load_profile(db).groups == 1
    sel.undo_last(project.id, ratings_only=True)
    assert not load_profile(db).groups and sel.get(b).rating == 5
    sel.set_rating([b], 4)
    sel.set_rating([a], 0)
    assert not load_profile(db).groups
    sel.undo_last(project.id, ratings_only=True)
    assert load_profile(db).groups == 1
    sel.set_rating([a], 3, learn=False)
    assert load_profile(db).manual == 1 and not load_profile(db).groups
    sel.reset_learning()
    sel.undo_last(project.id, ratings_only=True)
    assert not load_profile(db).manual and sel.get(a).rating == 2
    sel.set_rating([b], 5)
    assert not load_profile(db).groups


def test_only_intact_current_pairs_cross_project_and_missing_source(catalogue, tmp_path):
    ctx = catalogue
    db = ctx.database
    first, a = seed(ctx, tmp_path / "first", n=4, rate=True)
    second, b = seed(ctx, tmp_path / "second", n=4, rate=True)
    p = load_profile(db)
    assert p.ready and p.groups == p.pairs == 8 and p.projects == 2
    with db.write_session() as session:
        session.get(Photo, a[0].id).scan_status = "REPLACED"
        session.get(Photo, a[2].id).scan_status = "MISSING"
        session.get(Photo, a[4].id).file_hash = "changed"
        # Simulate rating history written by the old client with no provenance.
        session.execute(delete(RatingOrigin).where(RatingOrigin.history_id.in_(
            select(SelectionHistory.id).where(SelectionHistory.photo_id == a[6].id))))
    assert load_profile(db).groups == 4
    clear_picks(db, second.id, {b[0].id})
    assert load_profile(db).groups == 3
    assert ctx.selections.get(b[0].id).rating == 2
    with db.write_session() as session:
        for row, patch in zip([b[2], b[4], b[6]], [
            dict(mixed=True), dict(review=True), dict(scores=[0])
        ]):
            pick = session.scalar(select(AIAnalysis).filter_by(photo_id=row.id))
            pick.result_json = json.dumps(dict(json.loads(pick.result_json), **patch))
    assert load_profile(db).groups == 0


def test_upgrade_from_unlabelled_history_and_legacy_results(catalogue, tmp_path):
    ctx = catalogue
    project, photos = seed(ctx, tmp_path / "old", rate=True)
    db = ctx.database
    # Recreate just the pre-0.5 database shape, in a temporary test catalogue.
    with db.engine.begin() as connection:
        RatingOrigin.__table__.drop(connection)
    with db.write_session() as session:
        for row in session.scalars(select(AIAnalysis)):
            result = json.loads(row.result_json)
            result.pop("scores")
            result["version"] = LEGACY_VERSION
            row.result_json = json.dumps(result)
    db.create_schema()
    db.create_schema()
    apply_picks(db, project.id, photos)
    assert [p.pick["rank"] for p in photos] == [1, 0]
    assert [ctx.selections.get(p.id).rating for p in photos] == [2, 5]
    assert not load_profile(db).manual
    ctx.selections.set_rating([photos[0].id], 3)
    assert load_profile(db).manual == 1 and load_profile(db).groups == 0


class Scored:
    def __init__(self, missing=False):
        self.missing = missing
        self.calls = 0

    def compare(self, model, images, independent):
        self.calls += 1
        items = [dict(id=i+1, grade="好", rank=int(i == 0), reason="合成", review=False,
                      scores=None if self.missing else scores)
                 for i, scores in enumerate((A, B))]
        return Receipt(json.dumps(dict(mixed=False, photos=items)), 800, 180)

    def close(self):
        pass


def test_live_code_path_score_prompt_cache_and_no_rating_leak(catalogue, tmp_path):
    ctx = catalogue
    project, photos = seed(ctx, tmp_path / "events", rate=True)
    db = ctx.database
    clear_picks(db, project.id, {p.id for p in photos})
    before = source_snapshot(tmp_path / "events")
    requests = []

    def transport(request):
        payload = json.loads(request.content)
        requests.append(payload)
        assert "scores" in payload["messages"][0]["content"]
        assert not any(word in str(payload) for word in ("rating", "learned", "test-00", str(project.id)))
        data = Scored().compare(FLASH, [], False)
        return httpx.Response(200, json={"usage": {"prompt_tokens": 800, "completion_tokens": 180},
                                        "choices": [{"message": {"content": data.text}}]})

    def analyze(client, scored=True):
        return PickRun(db, ctx.thumbnail_generator, project, photos,
                       Options(scored=scored), client=client).run()

    assert analyze(Scored(), False).done == 2
    assert load_profile(db).groups == 0
    assert analyze(QwenClient("offline", httpx.MockTransport(transport))).done == 2
    assert len(requests) == 1 and load_profile(db).groups == 1
    ctx.selections.set_rating([photos[0].id], 3)
    assert analyze(Scored()).cached == 2
    assert analyze(Scored(), False).cached == 2
    ctx.selections.reset_learning()
    assert analyze(Scored()).cached == 2
    assert not load_profile(db).manual
    with db.session() as session:
        assert len(session.scalars(select(AIUsage)).all()) == 2
    assert before == source_snapshot(tmp_path / "events")
    clear_picks(db, project.id, {p.id for p in photos})
    response = analyze(Scored(missing=True))
    assert response.done == response.unscored == 2


def test_grid_settings_and_reset_workflow(qtbot, catalogue, tmp_path, monkeypatch):
    ctx = catalogue
    seed(ctx, tmp_path / "rated", n=MIN_GROUPS, rate=True)
    project, rows = seed(ctx, tmp_path / "new")
    win = MainWindow(ctx, restore=False)
    qtbot.addWidget(win)
    win.show()
    win.open_path(Path(project.source_path), scan=False)
    qtbot.waitUntil(lambda: not win.profile_loader.dirty)
    assert [p.pick["rank"] for p in win._all] == [0, 1]
    def read_details():
        details = QApplication.activeModalWidget()
        assert "人物互动" in details.text() and "新闻表现力" in details.text()
        assert "满分 100" in details.text()
        details.accept()
    QTimer.singleShot(0, read_details)
    win.details()
    win.picks.best.click()
    assert win.model.rowCount() == 1 and win.model.photo_at(0).id == rows[1].id
    assert "偏好" in win.status.text()
    win.picks.best.click()
    assert not any(p.rating for p in win._all)
    saved = win.current_preferences()

    def pause():
        dlg = QApplication.activeModalWidget()
        assert dlg.learning.chart.values[4] > 10
        dlg.learning.enabled.click()
        dlg.learning.strength.setValue(80)
        dlg.save.click()

    QTimer.singleShot(0, pause)
    win.open_settings(4)
    assert not Preferences.read(win.settings).learning
    assert [p.pick["rank"] for p in win._all] == [1, 0]
    monkeypatch.setattr("frameflow.ui.dialogs.pick_dialog.load_key", lambda: "offline")
    picker = PickDialog(win._all, [], win)
    qtbot.addWidget(picker)
    assert not picker.options.scored and not picker.consent.isChecked()
    win.rate(3)
    assert load_profile(ctx.database).manual == 2 * MIN_GROUPS
    win.undo()
    win.profile_loader.request()
    qtbot.waitUntil(lambda: not win.profile_loader.dirty)
    dlg = SettingsDialog(win, saved, 4)
    qtbot.addWidget(dlg)
    dlg.show()

    def confirm():
        msg = QApplication.activeModalWidget()
        assert isinstance(msg, QMessageBox)
        next(b for b in msg.buttons() if b.text() == "重置学习").click()

    QTimer.singleShot(0, confirm)
    dlg.learning.forget.click()
    assert dlg.learning.reset_pending
    dlg.cancel.click()
    assert load_profile(ctx.database).groups == MIN_GROUPS

    def confirm_save():
        settings = QApplication.activeModalWidget()
        QTimer.singleShot(0, confirm)
        settings.learning.forget.click()
        settings.learning.enabled.setChecked(True)
        settings.save.click()

    QTimer.singleShot(0, confirm_save)
    win.open_settings(4)
    assert not load_profile(ctx.database).manual
    assert win.prefs.learning and [p.pick["rank"] for p in win._all] == [1, 0]
    assert len(ctx.photos.list_for_project(project.id)) == 2
    assert all(p.pick["version"] == VERSION for p in win._all)
    win.close()


def test_loader_error_does_not_block_ratings_then_retries(qtbot, catalogue, tmp_path, monkeypatch):
    ctx = catalogue
    project, _ = seed(ctx, tmp_path / "test-fallback")
    win = MainWindow(ctx, restore=False)
    qtbot.addWidget(win)
    win.show()
    with monkeypatch.context() as patch:
        def unavailable(_):
            raise OSError("simulated feedback failure")
        patch.setattr("frameflow.ui.learning.load_profile", unavailable)
        win.open_path(Path(project.source_path), scan=False)
        qtbot.waitUntil(lambda: win.profile_loader.failed)
        assert [p.pick["rank"] for p in win._all] == [1, 0]
        win.rate(4)
        assert ctx.selections.get(win._all[0].id).rating == 4
    win.profile_loader.request()
    qtbot.waitUntil(lambda: not win.profile_loader.dirty)
    assert win.profile_loader.profile.manual == 1 and not win.profile_loader.failed
    win.close()


def test_auto_star_preview_uses_opening_ranks_and_never_feeds_itself(qtbot, catalogue, tmp_path):
    ctx = catalogue
    seed(ctx, tmp_path / "prior", MIN_GROUPS, rate=True)
    project, photos = seed(ctx, tmp_path / "unrated")
    win = MainWindow(ctx, restore=False)
    qtbot.addWidget(win)
    win.show()
    win.open_path(Path(project.source_path), scan=False)
    qtbot.waitUntil(lambda: not win.profile_loader.dirty)
    assert [p.pick["rank"] for p in win._all] == [0, 1]

    def approve():
        dlg = QApplication.activeModalWidget()
        # The background worker finishes with a different order after the dialog opened.
        win.profile_loader.reset()
        dlg.best.click()
        assert list(dlg.ratings) == [photos[1].id]
        dlg.apply.click()

    QTimer.singleShot(0, approve)
    win.auto_rate()
    assert [p.rating for p in win._all] == [0, 5]
    assert load_profile(ctx.database).manual == 2 * MIN_GROUPS
    win.close()
