"""Incremental Git-SHA resolution and diff --name-status file classifier."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from ontology_toolkit.domain.result import Err, Ok, Result


@dataclass(frozen=True)
class GitDiffResult:
    changed_files: tuple[Path, ...]
    deleted_files: tuple[Path, ...]


def resolve_head_sha(repo_path: Path) -> str | None:
    """Return the current HEAD commit SHA for a git repository, or None."""
    proc = _run_git(repo_path, "rev-parse", "HEAD")
    if proc.returncode != 0:
        return None
    sha = proc.stdout.strip()
    return sha if sha else None


def is_ancestor_sha(repo_path: Path, old_sha: str, head_sha: str) -> bool:
    """Return True when old_sha is an ancestor of head_sha in repo_path."""
    if not old_sha or not head_sha:
        return False
    proc = _run_git(repo_path, "merge-base", "--is-ancestor", old_sha, head_sha)
    return proc.returncode == 0


def compute_changed_paths(repo_path: Path, old_sha: str, head_sha: str) -> Result[GitDiffResult]:
    """Classify added/modified vs deleted files between old_sha and head_sha."""
    resolved_repo = repo_path.resolve()
    proc = _run_git(
        resolved_repo,
        "-c",
        "core.quotepath=false",
        "diff",
        "--name-status",
        "--relative",
        f"{old_sha}..{head_sha}",
    )
    if proc.returncode != 0:
        return Err(error=proc.stderr.strip() or "git diff failed", code="git_diff_failed")
    changed: list[Path] = []
    deleted: list[Path] = []
    for line in proc.stdout.splitlines():
        _parse_diff_line(resolved_repo, line, changed, deleted)
    return Ok(GitDiffResult(changed_files=tuple(changed), deleted_files=tuple(deleted)))


def _parse_diff_line(
    repo_path: Path,
    line: str,
    changed: list[Path],
    deleted: list[Path],
) -> None:
    parts = line.split("\t")
    if len(parts) < 2:
        return
    status = parts[0]
    if status.startswith("D"):
        deleted.append((repo_path / parts[1]).resolve())
    elif status.startswith("R") and len(parts) >= 3:
        deleted.append((repo_path / parts[1]).resolve())
        changed.append((repo_path / parts[2]).resolve())
    elif status.startswith("C") and len(parts) >= 3:
        changed.append((repo_path / parts[2]).resolve())
    else:
        changed.append((repo_path / parts[1]).resolve())


def _run_git(repo_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_path), *args],
        capture_output=True,
        text=True,
        check=False,
    )
