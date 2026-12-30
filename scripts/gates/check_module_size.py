#!/usr/bin/env python3
"""ONT-SIZE-R001 — New modules over 200 lines block; modified legacy ones warn.

Violation prevented: God Class / God Method at module scale. Anchors strictly to
`--root` or `git rev-parse --show-toplevel` (never cwd, per ONT-GUARD-R001).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

DEFAULT_MAX_LINES = 200
SOURCE_SUFFIXES = (".py",)
EXEMPT_DIRS = frozenset({"tests", "e2e", "__tests__", ".venv", "venv", ".worktrees", "worktrees"})
OWN_SOURCE = Path(__file__).resolve()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    root = resolve_root(args.root)
    return run_gate(root, args.new_files, args.modified_files, args.max_lines)


def run_gate(root: Path, new_files: list[str], modified_files: list[str], max_lines: int) -> int:
    too_big_new = find_oversized(root, new_files, max_lines)
    too_big_mod = find_oversized(root, modified_files, max_lines)
    report(too_big_new, max_lines, "ERROR", "split into cohesive modules before adding")
    report(too_big_mod, max_lines, "WARNING", "extract a module on your next touch")
    return 1 if too_big_new else 0


def find_oversized(root: Path, relative_paths: list[str], max_lines: int) -> list[tuple[str, int]]:
    measured = [(p, count_lines(root / p)) for p in relative_paths if is_size_checked(root, p)]
    return [(path, lines) for path, lines in measured if lines > max_lines]


def is_size_checked(root: Path, relative_path: str) -> bool:
    path = root / relative_path
    if path.suffix not in SOURCE_SUFFIXES or not path.is_file():
        return False
    if path.resolve() == OWN_SOURCE:
        return False
    directories = {part.lower() for part in Path(relative_path).parts[:-1]}
    return not bool(directories & EXEMPT_DIRS)


def count_lines(path: Path) -> int:
    return len(path.read_text(encoding="utf-8", errors="replace").splitlines())


def report(oversized: list[tuple[str, int]], max_lines: int, label: str, advice: str) -> None:
    for path, lines in oversized:
        print(
            f"ONT-SIZE-R001 {label}: {path} has {lines} lines (max {max_lines}); {advice}",
            file=sys.stderr,
        )


def resolve_root(explicit_root: str | None) -> Path:
    if explicit_root:
        return Path(explicit_root).resolve()
    top_level = subprocess.check_output(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=OWN_SOURCE.parent,
        text=True,
    )
    return Path(top_level.strip())


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ONT-SIZE-R001 module line-count gate")
    parser.add_argument("--root", help="repository root; defaults to git top-level")
    parser.add_argument("--max-lines", type=int, default=DEFAULT_MAX_LINES)
    parser.add_argument("--new-files", nargs="*", default=[])
    parser.add_argument("--modified-files", nargs="*", default=[])
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(main())
