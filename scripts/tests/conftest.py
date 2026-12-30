from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def pinned_semgrep(repo_root: Path) -> Path:
    launcher = repo_root / "scripts" / "semgrep-pinned.sh"
    assert launcher.is_file(), f"missing pinned semgrep launcher: {launcher}"
    return launcher
