from __future__ import annotations

import threading
from pathlib import Path

import pytest

from frameflow.ai.provider import AIProviderError, AIResult, AIResultModel, parse_json_content
from frameflow.ai.service import AIService
from frameflow.core.image.thumbnails import ThumbnailGenerator
from frameflow.core.selection.service import SelectionService
from tests.helpers import make_jpeg, make_pattern_jpeg


class FakeProvider:
    name = "fake"
    model = "fake-vision"

    def __init__(self, fail: bool = False):
        self.fail = fail
        self.calls = 0

    def analyze_photo(self, image_bytes, photo_ref, cancel_event=None):
        self.calls += 1
        if self.fail:
            raise AIProviderError("simulated provider failure")
        return AIResult(
            result=AIResultModel(
                risk_level="LOW",
                risk_types=["motion_blur"],
                scene="indoor_event",
                technical_score=82,
                confidence=0.8,
                reasoning="测试建议，仅供参考",
                recommendation="REVIEW",
            ),
            input_tokens=100,
            output_tokens=40,
        )


def test_ai_results_are_separate_from_human_selection(tmp_path: Path, make_service):
    paths, database, projects, photos, scan_service = make_service
    root = tmp_path / "source"
    make_pattern_jpeg(root / "a.jpg", offset=0)
    make_pattern_jpeg(root / "b.jpg", offset=80)
    project = projects.create("AI", root, None, None)
    scan_service.scan(project.id, root, recursive=True)
    rows = photos.list_for_project(project.id)
    SelectionService(database).set_status([rows[0].id], "SELECTED")

    service = AIService(database, photos, ThumbnailGenerator(paths))
    provider = FakeProvider()
    summary = service.analyze_photos(project.id, [row.id for row in rows], provider)
    assert summary.analyzed == 2
    assert summary.errors == 0
    assert provider.calls == 2
    results = service.results_for_project(project.id)
    assert all(result.status == "ANALYZED" for result in results.values())
    assert all(result.scene == "indoor_event" for result in results.values())
    # AI writes recommendations only; human decision is untouched.
    assert photos.list_for_project(project.id, status="SELECTED")[0].id == rows[0].id
    assert service.usage_for_project(project.id) == (2, 200, 80)

    provider_again = FakeProvider()
    cached = service.analyze_photos(project.id, [row.id for row in rows], provider_again)
    assert cached.cached == 2
    assert provider_again.calls == 0
    database.dispose()


def test_ai_failure_does_not_break_selection(tmp_path: Path, make_service):
    paths, database, projects, photos, scan_service = make_service
    root = tmp_path / "source"
    make_jpeg(root / "a.jpg")
    project = projects.create("AI fail", root, None, None)
    scan_service.scan(project.id, root, recursive=True)
    row = photos.list_for_project(project.id)[0]
    SelectionService(database).set_status([row.id], "SELECTED")
    service = AIService(database, photos, ThumbnailGenerator(paths))
    summary = service.analyze_photos(project.id, [row.id], FakeProvider(fail=True))
    assert summary.errors == 1
    assert photos.list_for_project(project.id, status="SELECTED")[0].id == row.id
    assert service.results_for_project(project.id)[row.id].status == "FAILED"
    database.dispose()


def test_parse_json_content_tolerates_fences():
    result = parse_json_content(
        '```json\n{"risk_level":"HIGH","risk_types":["blur"],"scene":"stage",'
        '"technical_score":30,"confidence":0.9,"reasoning":"test","recommendation":"REJECT"}\n```'
    )
    assert result.risk_level == "HIGH"
    assert result.recommendation == "REJECT"
