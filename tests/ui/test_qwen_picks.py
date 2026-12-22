import base64
from io import BytesIO
import json
from pathlib import Path

import httpx
from PIL import Image
import pytest
from sqlalchemy import select

from frameflow.ai.picks import TASK, Options, PickRun, apply_picks, clear_picks
from frameflow.ai.qwen import DETAIL, FLASH, ENDPOINT, PickError, QwenClient, Receipt, fee, parse_result
from frameflow.core.storage.device import volume_identity
from frameflow.db.models import AIAnalysis, AIUsage, SelectionHistory
from frameflow.ui.dialogs.pick_dialog import PickDialog
from frameflow.ui.main_window import MainWindow
from tests.ui.test_main_window import make_context


def response(n, mixed=False, review=False):
    return json.dumps(dict(mixed=mixed, photos=[
        dict(id=i + 1, grade="好" if i == 0 else "一般", reason="主体清晰", rank=min(2, i + 1) if i < 2 else 0,
             review=review) for i in range(n)
    ]))


class Fake:
    def __init__(self, mixed=False, review=False):
        self.calls = []
        self.mixed, self.review = mixed, review

    def compare(self, model, images, independent):
        self.calls.append((model, images, independent))
        return Receipt(response(len(images), self.mixed, self.review), 1024, 100)

    def close(self):
        pass


@pytest.fixture
def album(tmp_path, qapp):
    ctx, db = make_context(tmp_path)
    card = tmp_path / "card"
    card.mkdir()
    image = Image.new("RGB", (1600, 1000), (100, 120, 140))
    exif = Image.Exif()
    exif[270] = "private caption"
    for i in range(10):
        image.save(card / f"PRIVATE-{i}.jpg", exif=exif)
    vol = volume_identity(card)
    project = ctx.projects.create("event", card, vol.volume_id, vol.relative_root)
    ctx.scan_service.scan(project.id, card, False)
    photos = ctx.photos.list_for_project(project.id, sort="capture_asc")
    assert len(photos) == 10
    yield ctx, project, photos
    db.dispose()


def run(album, fake, n=3, options=Options()):
    ctx, project, photos = album
    return PickRun(ctx.database, ctx.thumbnail_generator, project, photos[:n], options, client=fake).run()


def test_qwen_real_payload_and_rating_isolation(album):
    ctx, project, photos = album
    ctx.selections.set_rating([photos[1].id], 5)
    called = []

    def transport(request):
        assert str(request.url) == ENDPOINT
        assert request.headers['authorization'] == 'Bearer test-token'
        payload = json.loads(request.content)
        assert not payload['enable_thinking']
        assert "PRIVATE" not in str(payload) and "private caption" not in str(payload)
        images = [c for c in payload['messages'][1]['content'] if c['type'] == 'image_url']
        for item in images:
            raw = base64.b64decode(item['image_url']['url'].split(',')[1])
            with Image.open(BytesIO(raw)) as im:
                assert im.format == 'JPEG' and not im.getexif() and max(im.size) <= 768
        called.append(len(images))
        return httpx.Response(200, json={'usage': {'prompt_tokens': 2000, 'completion_tokens': 200},
                             'choices': [{'message': {'content': response(3)}}]})

    summary = run(album, QwenClient("test-token", httpx.MockTransport(transport)))
    assert called == [3] and summary.done == 3 and summary.cost == fee(FLASH, 2000, 200)
    assert ctx.selections.get(photos[1].id).rating == 5
    with ctx.database.session() as s:
        assert len(s.scalars(select(SelectionHistory)).all()) == 1
        assert len(s.scalars(select(AIAnalysis)).all()) == 3
        assert s.scalar(select(AIUsage)).input_tokens == 2000
    apply_picks(ctx.database, project.id, photos)
    assert [p.pick["rank"] for p in photos[:3]] == [1, 2, 0]
    assert not photos[3].pick and ctx.ai.results_for_project(project.id) == {}
    fake = Fake()
    assert run(album, fake).cached == 3 and not fake.calls
    assert run(album, fake, 2).cached == 0
    apply_picks(ctx.database, project.id, photos)
    assert photos[2].pick["mixed"]  # superseded group cannot hide the third photo
    photos[1].file_hash = "changed"
    apply_picks(ctx.database, project.id, photos)
    assert not photos[1].pick


def test_clear_only_this_projects_pick_history_and_reanalyze(album):
    ctx, project, photos = album
    db = ctx.database
    ids = {p.id for p in photos[:3]}
    assert run(album, Fake()).done == 3
    assert run(album, Fake(), options=Options(model=DETAIL)).done == 3
    with db.write_session() as session:
        assert len(session.scalars(select(AIAnalysis)).all()) == 6
        session.add(AIAnalysis(photo_id=photos[0].id, task_type="RISK_SCENE",
                               provider="older", model_name="older", prompt_version="1",
                               rules_version="1", preview_hash="legacy", cache_key="legacy"))
    assert clear_picks(db, "different-project", ids) == 0
    assert clear_picks(db, project.id, set()) == 0
    assert clear_picks(db, project.id, {photos[0].id}) == 1
    apply_picks(db, project.id, photos)
    assert photos[0].pick is None
    for p in photos[1:3]:
        assert p.pick["grade"] == "一般" and p.pick["incomplete"]
        assert p.pick["members"] == [photos[1].id, photos[2].id]
        assert p.pick["mixed"] and not p.pick["rank"]
    assert clear_picks(db, project.id, ids) == 2
    assert clear_picks(db, project.id, ids) == 0
    with db.session() as session:
        assert not session.scalar(select(AIAnalysis).where(AIAnalysis.task_type == TASK))
        assert session.scalar(select(AIAnalysis)).cache_key == "legacy"
        assert len(session.scalars(select(AIUsage)).all()) == 2
    fake = Fake()
    summary = run(album, fake)
    assert summary.done == 3 and summary.cached == 0 and len(fake.calls) == 1
    apply_picks(db, project.id, photos)
    assert [p.pick["rank"] for p in photos[:3]] == [1, 2, 0]


def test_large_groups_compete_across_chunks(album):
    fake = Fake()
    summary = run(album, fake, 10)
    assert [len(imgs) for _, imgs, _ in fake.calls] == [5, 5, 4]
    assert summary.done == 10
    ctx, project, photos = album
    apply_picks(ctx.database, project.id, photos)
    assert sorted(p.pick["rank"] for p in photos) == [0] * 8 + [1, 2]


def test_detail_is_opt_in_and_mixed_groups_never_collapse(album):
    fake = Fake(review=True)
    r = run(album, fake, 2, Options(refine=True))
    assert r.refined == 2 and len(fake.calls) == 2
    model, images, _ = fake.calls[-1]
    assert model == DETAIL and images[0].width == 1536
    assert run(album, Fake(mixed=True), 3).done == 3
    ctx, project, photos = album
    apply_picks(ctx.database, project.id, photos)
    assert all(p.pick["mixed"] and not p.pick["rank"] for p in photos[:3])


def test_consent_and_filter(qtbot, album, monkeypatch):
    ctx, project, photos = album
    monkeypatch.setattr("frameflow.ui.dialogs.pick_dialog.load_key", lambda: "test")
    dialog = PickDialog(photos, photos[:2])
    qtbot.addWidget(dialog)
    assert dialog.photos == photos[:2] and not dialog.start.isEnabled()
    dialog.consent.click()
    assert dialog.start.isEnabled()
    dialog.scope.setCurrentIndex(1)
    assert not dialog.start.isEnabled()
    assert run(album, Fake()).done == 3
    win = MainWindow(ctx, restore=False)
    qtbot.addWidget(win)
    win.open_path(Path(project.source_path), scan=False)
    win.picks.best.click()
    assert win.model.rowCount() == 9  # two picks and seven unanalysed photos
    win.picks.buttons["好"].click()
    assert win.model.rowCount() == 1
    win.compare.click()
    assert win.model.rowCount() == 3
    win.compare.click()
    assert win.model.rowCount() == 1
    win.filter(-1)
    assert win.model.rowCount() == 10
    win.close()


def test_cancel_changed_source_and_budget(album):
    ctx, project, photos = album
    fake = Fake()
    task = PickRun(ctx.database, ctx.thumbnail_generator, project, photos, Options(), client=fake)
    task.cancelled.set()
    assert "取消" in task.run().message and not fake.calls
    summary = run(album, fake, options=Options(budget=.00001))
    assert "预算" in summary.message and not fake.calls
    Path(photos[0].file_path).write_bytes(b"new")
    assert run(album, fake, 1).skipped == 1 and not fake.calls


def test_bad_indices_and_redacted_auth_errors(album):
    with pytest.raises(PickError):
        parse_result(response(1), 2, False)
    def deny(_):
        return httpx.Response(401, json={"message": "sensitive details"})
    result = run(album, QwenClient("credential", httpx.MockTransport(deny)))
    assert "401" in result.message and "sensitive" not in result.message and "credential" not in result.message
    assert not result.done


def test_key_and_consent_never_implicitly_call_api(album, qtbot, monkeypatch):
    from frameflow.ui.dialogs.qwen_key_dialog import QwenKeyDialog
    from frameflow.ai import qwen_key
    written = []
    monkeypatch.setattr(qwen_key.keyring, "set_password", lambda *v: written.append(v))
    dialog = QwenKeyDialog()
    qtbot.addWidget(dialog)
    dialog.field.setText("sk-" + "x" * 18)
    dialog.store()
    assert written[0][:2] == ("FrameFlow.Qwen", "dashscope_api_key")
    assert dialog.field.text() == ""
