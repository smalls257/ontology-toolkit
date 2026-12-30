"""Pruned directory walker and file-type filters for multi-repository scanning."""

from __future__ import annotations

from collections.abc import Iterator
import os
from pathlib import Path
import re

from ontology_toolkit.domain.result import Ok
from ontology_toolkit.extractors._shared import read_utf8_text

_GENERIC_CONTEXT_TOKENS = frozenset({"svc", "service", "api", "app", "repo"})

SKIP_DIRS = frozenset({
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".worktrees", "worktrees", "dist", "build", "bin", "obj", "coverage",
    "tests", "test", "__tests__", "e2e", "characterization",
})
TEST_FILE_SUFFIXES = (".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx", "tests.cs")


def is_test_dir_name(name: str) -> bool:
    lower = name.lower()
    return name in SKIP_DIRS or lower in SKIP_DIRS or lower.endswith((".tests", ".test"))


def is_test_filename(name: str) -> bool:
    lower = name.lower()
    return lower.startswith("test_") or lower.endswith("_test.py") or lower.endswith(TEST_FILE_SUFFIXES)


def iter_repo_files(repo_path: Path) -> Iterator[Path]:
    for dirpath, dirnames, filenames in os.walk(repo_path):
        dirnames[:] = [d for d in sorted(dirnames) if not is_test_dir_name(d)]
        base = Path(dirpath)
        for name in sorted(filenames):
            if is_test_filename(name):
                continue
            candidate = base / name
            if not candidate.is_symlink() and candidate.is_file():
                yield candidate


def is_skipped_path(file_path: Path, repo_path: Path) -> bool:
    try:
        rel_parts = file_path.resolve().relative_to(repo_path.resolve()).parts[:-1]
    except ValueError:
        return True
    return any(is_test_dir_name(part) for part in rel_parts) or is_test_filename(file_path.name)


def looks_like_openapi(file_path: Path) -> bool:
    name_lower = file_path.name.lower()
    if "openapi" in name_lower or "swagger" in name_lower:
        return True
    text_res = read_utf8_text(file_path)
    return isinstance(text_res, Ok) and "openapi" in text_res.value[:512].lower()


def looks_like_adr(file_path: Path) -> bool:
    return "adr" in str(file_path).lower()


def derive_context_slug(repo_name: str) -> str:
    """Derive a clean, space-free context slug from a repository directory name."""
    raw_tokens = re.split(r"[-_.\s]+", repo_name.strip().lower())
    tokens = [re.sub(r"[^a-z0-9_]", "", tok) for tok in raw_tokens]
    tokens = [tok for tok in tokens if tok]
    alpha_tokens = [tok for tok in tokens if any(ch.isalpha() for ch in tok)]
    preferred = [tok for tok in alpha_tokens if tok not in _GENERIC_CONTEXT_TOKENS]
    if preferred:
        return preferred[0]
    if alpha_tokens:
        return alpha_tokens[0]
    return tokens[0] if tokens else "default"
