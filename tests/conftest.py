from __future__ import annotations

import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def repo_copy(tmp_path: Path) -> Path:
    """A disposable copy of the parts of the repository that validate.py and export.py read."""
    dest = tmp_path / "kit"
    for name in (".claude-plugin", "plugins", "exports"):
        shutil.copytree(REPO / name, dest / name, ignore=shutil.ignore_patterns("__pycache__"))
    return dest
