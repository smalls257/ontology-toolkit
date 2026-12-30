"""Ensure every Semgrep rule pack scans at least one real tracked target file."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SEMGREP_DIR = REPO_ROOT / ".semgrep"
SEMGREP_LAUNCHER = REPO_ROOT / "scripts" / "semgrep-pinned.sh"

PACK_TARGETS = {
    "core": ["src/ontology_toolkit", "scripts"],
    "guardrails": ["scripts"],
}


def _rule_files() -> list[Path]:
    return sorted(p for p in SEMGREP_DIR.rglob("*.yaml") if p.is_file())


@pytest.mark.parametrize("rule_file", _rule_files(), ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_pack_scans_at_least_one_target(rule_file: Path) -> None:
    surface = rule_file.parent.name
    targets = PACK_TARGETS.get(surface)
    assert targets is not None, f"unmapped semgrep surface {surface!r} for {rule_file}"
    proc = subprocess.run(
        [str(SEMGREP_LAUNCHER), "scan", "--config", str(rule_file), *targets, "--metrics=off", "--json", "-q"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    payload = json.loads(proc.stdout)
    scanned = payload.get("paths", {}).get("scanned", [])
    assert len(scanned) > 0, f"{rule_file.relative_to(REPO_ROOT)} scanned ZERO targets against {targets}"
