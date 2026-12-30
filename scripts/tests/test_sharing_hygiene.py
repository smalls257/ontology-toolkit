"""Ensure zero personal names, handles, emails, hostnames, or macOS home paths are tracked.

Reads operator-local regexes from `~/.config/software-factory/personal-identifiers.txt`
when present on the machine (never embedding personal tokens inside the public tree),
plus a universal macOS home-directory prefix check.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
IDENTIFIERS_FILE = Path(
    os.environ.get(
        "FACTORY_PERSONAL_IDENTIFIERS_FILE",
        Path.home() / ".config/software-factory/personal-identifiers.txt",
    )
)
HOME_PATH_RE = re.compile(r"/[U]sers/(?!\$)")


def _load_personal_regex(path: Path) -> re.Pattern[str] | None:
    if not path.is_file():
        return None
    lines = [
        ln.strip()
        for ln in path.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    return re.compile("|".join(lines), re.IGNORECASE) if lines else None


def _tracked_files(root: Path) -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True)
    return [rel for rel in out.stdout.splitlines() if (root / rel).is_file()]


def _find_offenders(root: Path, paths: list[str], personal_re: re.Pattern[str] | None) -> list[str]:
    offenders: list[str] = []
    for rel in paths:
        body = (root / rel).read_text(encoding="utf-8", errors="ignore")
        if (personal_re and personal_re.search(body)) or HOME_PATH_RE.search(body):
            offenders.append(rel)
    return offenders


def test_no_personal_identifiers_or_home_paths_in_tracked_tree() -> None:
    personal_re = _load_personal_regex(IDENTIFIERS_FILE)
    assert _find_offenders(REPO_ROOT, _tracked_files(REPO_ROOT), personal_re) == []


def test_sharing_hygiene_catches_planted_home_and_identifier(tmp_path: Path) -> None:
    (tmp_path / "leak_home.txt").write_text("/Us" + "ers/someone/project\n", encoding="utf-8")
    (tmp_path / "leak_id.txt").write_text("Owned by Private-Corp-Handle\n", encoding="utf-8")
    (tmp_path / "clean.txt").write_text("REST route /users/{id} in example-org\n", encoding="utf-8")
    ids_file = tmp_path / "ids.txt"
    ids_file.write_text("private-corp-handle\n", encoding="utf-8")
    pat = _load_personal_regex(ids_file)
    found = _find_offenders(tmp_path, ["leak_home.txt", "leak_id.txt", "clean.txt"], pat)
    assert found == ["leak_home.txt", "leak_id.txt"]
