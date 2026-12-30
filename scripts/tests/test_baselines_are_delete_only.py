"""Greenfield ratchet discipline: complexity & rule-ledger exemptions stay empty."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _active_lines(path: Path) -> list[str]:
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()]
    return [ln for ln in lines if ln and not ln.startswith("#")]


def test_lizard_whitelist_stays_empty() -> None:
    entries = _active_lines(REPO_ROOT / ".lizard-whitelist.txt")
    assert entries == [], f"Do not add waivers to .lizard-whitelist.txt; refactor instead: {entries}"


def test_rule_ledger_baseline_stays_empty() -> None:
    entries = _active_lines(REPO_ROOT / "scripts" / "ratchet" / "rule_ledger_baseline.txt")
    assert entries == [], f"Every rule ID in AGENTS.md must be mechanically enforced: {entries}"
