#!/usr/bin/env python3
"""ONT-LEDGER-R001 — Declared rule IDs in AGENTS.md vs mechanical enforcers.

Violation prevented: Paper Tiger. Every rule ID claimed in `AGENTS.md` must be
backed by a Semgrep rule `id:` or an executable test in `scripts/tests/` or
`tests/`. Baseline starts empty (0 unenforced IDs allowed).
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

import yaml

RULE_ID = re.compile(r"\bONT-[A-Z0-9]+-R[0-9]+[a-z]?\b")
BASELINE_REL = "scripts/ratchet/rule_ledger_baseline.txt"
EXCLUDED_PARTS = frozenset({".git", ".venv", "venv", ".worktrees", "worktrees", "__pycache__"})
OWN_SOURCE = Path(__file__).resolve()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    root = resolve_root(args.root)
    return check_parity(root)


def check_parity(root: Path) -> int:
    declared = harvest_declared_ids(root)
    enforced = harvest_enforced_ids(root)
    baseline = load_baseline_ids(root / BASELINE_REL)
    unenforced_new = sorted((declared - enforced) - baseline)
    if unenforced_new:
        print(
            f"ONT-LEDGER-R001 FAIL: unenforced rule IDs in AGENTS.md: {unenforced_new}",
            file=sys.stderr,
        )
        return 1
    print(f"ONT-LEDGER-R001: OK — {len(declared)} declared rule ID(s), {len(enforced)} enforced.")
    return 0


def harvest_declared_ids(root: Path) -> set[str]:
    found: set[str] = set()
    for path in root.rglob("AGENTS.md"):
        if is_relevant(root, path):
            found.update(RULE_ID.findall(path.read_text(encoding="utf-8")))
    return found


def harvest_enforced_ids(root: Path) -> set[str]:
    found = harvest_semgrep_rule_ids(root / ".semgrep")
    for pattern in ("scripts/tests/*.py", "tests/architecture/*.py"):
        for path in root.glob(pattern):
            found.update(RULE_ID.findall(path.read_text(encoding="utf-8")))
    return found


def harvest_semgrep_rule_ids(semgrep_dir: Path) -> set[str]:
    found: set[str] = set()
    if not semgrep_dir.is_dir():
        return found
    for path in semgrep_dir.rglob("*.yaml"):
        document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for rule in document.get("rules", []):
            found.update(RULE_ID.findall(str(rule.get("id", ""))))
    return found


def load_baseline_ids(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()]
    return {ln for ln in lines if ln and not ln.startswith("#")}


def is_relevant(root: Path, path: Path) -> bool:
    return not bool(EXCLUDED_PARTS & set(path.relative_to(root).parts))


def resolve_root(explicit_root: str | None) -> Path:
    if explicit_root:
        return Path(explicit_root).resolve()
    top = subprocess.check_output(["git", "rev-parse", "--show-toplevel"], cwd=OWN_SOURCE.parent, text=True)
    return Path(top.strip())


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ONT-LEDGER-R001 rule-ledger parity gate")
    parser.add_argument("--root", help="repository root")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(main())
