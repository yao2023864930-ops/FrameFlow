from __future__ import annotations

import subprocess
from pathlib import Path

from frameflow.core.integrations.lightroom import (
    LightroomInstallation,
    LightroomIntegration,
)


def test_detection_does_not_crash():
    installs = LightroomIntegration().detect()
    assert isinstance(installs, list)
    for installation in installs:
        assert installation.product in {"classic", "cloud"}
        assert installation.executable.exists()


def test_open_paths_builds_lightroom_command(tmp_path: Path, monkeypatch):
    image = tmp_path / "a.jpg"
    image.write_bytes(b"jpeg")
    captured = {}

    class FakeProcess:
        pass

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return FakeProcess()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    installation = LightroomInstallation(
        product="classic",
        name="Adobe Lightroom Classic",
        executable=Path("C:/Program Files/Adobe/Adobe Lightroom Classic/Lightroom.exe"),
    )
    LightroomIntegration().open_paths([image], installation)
    assert captured["command"][-1] == str(image.resolve())
    assert str(installation.executable) in captured["command"][0]
