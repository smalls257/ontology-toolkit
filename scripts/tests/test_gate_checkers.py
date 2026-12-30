"""Planted-violation unit tests for Python & shell guardrail checkers.

Asserts mechanical enforcement for ONT-COMP-R001, ONT-SIZE-R001, ONT-CORE-R001,
ONT-LEDGER-R001, ONT-EXPIRY-R001, and ONT-FLOOR-R001.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_module_size_gate_blocks_new_file_over_200_lines(tmp_path: Path) -> None:
    big = tmp_path / "src" / "oversized.py"
    big.parent.mkdir(parents=True)
    big.write_text("\n".join("x = 1" for _ in range(205)) + "\n", encoding="utf-8")
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "gates" / "check_module_size.py"),
            "--root",
            str(tmp_path),
            "--new-files",
            "src/oversized.py",
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "ONT-SIZE-R001 ERROR" in proc.stderr


def test_complexity_gate_blocks_ccn_above_15(tmp_path: Path) -> None:
    (tmp_path / ".lizard-whitelist.txt").write_text("", encoding="utf-8")
    src_dir = tmp_path / "src" / "ontology_toolkit"
    (tmp_path / "scripts").mkdir()
    src_dir.mkdir(parents=True)
    branches = "\n".join(f"    if x == {i}:\n        return {i}" for i in range(17))
    (src_dir / "god_method.py").write_text(f"def too_complex(x: int) -> int:\n{branches}\n    return 0\n")
    proc = subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "gates" / "check_complexity.sh"), "--root", str(tmp_path)],
        capture_output=True,
        text=True,
        env={"PATH": subprocess.os.environ["PATH"], "PYTHON": sys.executable},
    )
    assert proc.returncode == 1
    assert "ONT-COMP-R001" in proc.stdout


def test_rule_ledger_fails_when_agents_md_declares_unenforced_id(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("Unbacked rule: ONT-FAKE-R999\n", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "check_rule_ledger.py"), "--root", str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "ONT-FAKE-R999" in proc.stderr


def test_expiry_checker_fails_on_past_deadline(tmp_path: Path) -> None:
    gates_dir = tmp_path / "scripts" / "gates"
    gates_dir.mkdir(parents=True)
    manifest = gates_dir / "temp_waiver.txt"
    manifest.write_text("# expires: 2026-01-01\n# owner: @architect\n# reason: temporary migration\n")
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "gates" / "check_expiries.py"),
            "--root",
            str(tmp_path),
            "--today",
            "2026-12-29",
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "ONT-EXPIRY-R001 EXPIRED" in proc.stderr


def test_suite_floor_rejects_zero_or_skipped_log(tmp_path: Path) -> None:
    floors = tmp_path / "floors.json"
    floors.write_text(json.dumps({"demo": {"min_passed": 3, "max_skipped": 0}}))
    bad_log = tmp_path / "pytest.log"
    bad_log.write_text("====== 3 passed, 1 skipped in 0.12s ======\n")
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "gates" / "assert_suite_floor.py"),
            "demo",
            str(bad_log),
            str(floors),
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1


def test_import_linter_contract_defines_external_package_check() -> None:
    cfg = (REPO_ROOT / ".importlinter").read_text(encoding="utf-8")
    assert "include_external_packages = True" in cfg
    assert "ONT-CORE-R001" in cfg
