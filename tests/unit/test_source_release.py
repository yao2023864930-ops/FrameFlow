"""The public snapshot should never depend on an unfiltered copy of the workspace."""
from pathlib import Path
import runpy

import pytest


validate = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/source_release.py"))["validate"]


@pytest.mark.parametrize("name", [
    "src/frameflow/settings.ini", "tests/photos/sample.NEF", "data/frameflow.db",
    ".git/config", "../notes.py", "tests/../notes.py", "tests/.git/config.py", "tests/C:/foo.py",
    "docs/old-report.md", "tests/unexpected.jpg", "artifacts/photos/subject.png",
])
def test_reject_private_or_unsafe_paths(name):
    with pytest.raises(ValueError):
        validate(name, b"not public")


@pytest.mark.parametrize("data", [
    b"sk-" + b"x" * 48, b"github_pat_" + b"X" * 30,
    b"C:" + b"/Users/private/Desktop/demo", b"X:" + b"\\DCIM\\raw",
    b"api_key = '" + b"x" * 30 + b"'", b"binary\x00data",
])
def test_reject_secret_like_patterns_without_echoing_data(data):
    with pytest.raises(ValueError) as error:
        validate("src/frameflow/app.py", data)
    assert data.decode() not in str(error.value)


def test_only_the_reviewed_illustration_is_included():
    with pytest.raises(ValueError):
        validate("docs/images/preferences.png", b"some other screenshot")
    validate("tests/example.py", b"print('test')")
