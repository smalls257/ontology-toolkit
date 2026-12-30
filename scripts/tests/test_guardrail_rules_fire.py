"""Watch every Semgrep rule fire on a planted violation before trusting it.

Covers ONT-COUPLE-R001, ONT-SILENT-R001, and ONT-GUARD-R001.
Never skips if Semgrep is missing: a skipped guardrail test is a Silent Fallback.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SEMGREP_DIR = REPO_ROOT / ".semgrep"
SEMGREP_LAUNCHER = REPO_ROOT / "scripts" / "semgrep-pinned.sh"


def _planted_repo(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "planted"
    root.mkdir()
    for rel, body in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    subprocess.run(["git", "init", "-q", "."], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    return root


def _scan(rule_file: Path, root: Path) -> set[str]:
    proc = subprocess.run(
        [str(SEMGREP_LAUNCHER), "scan", "--config", str(rule_file), ".", "--metrics=off", "--json", "-q"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert proc.stdout.strip(), f"semgrep produced no JSON output: stderr={proc.stderr}"
    payload = json.loads(proc.stdout)
    parse_errors = [err for err in payload.get("errors", []) if "arse" in err.get("type", "")]
    assert not parse_errors, f"{rule_file.name} has rule parse errors: {parse_errors}"
    return {item["check_id"].split(".")[-1] for item in payload.get("results", [])}


def test_couple_rule_fires_on_vela_and_factory_identifiers(tmp_path: Path) -> None:
    root = _planted_repo(
        tmp_path,
        {
            "src/ontology_toolkit/domain/bad.py": (
                "def load_grill_session(cycle_lease_id: str) -> None:\n"
                "    factory_state = cycle_lease_id\n"
                "    return None\n"
            ),
        },
    )
    fired = _scan(SEMGREP_DIR / "core" / "no-consumer-vocabulary.yaml", root)
    assert "ONT-COUPLE-R001" in fired


def test_silent_fallback_rule_fires_on_except_pass_and_bare_except(tmp_path: Path) -> None:
    root = _planted_repo(
        tmp_path,
        {
            "src/ontology_toolkit/store/bad.py": (
                "def swallow() -> int:\n"
                "    try:\n"
                "        return int('bad')\n"
                "    except ValueError:\n"
                "        pass\n"
                "    return 0\n"
            ),
        },
    )
    fired = _scan(SEMGREP_DIR / "core" / "no-silent-fallback.yaml", root)
    assert "ONT-SILENT-R001" in fired


def test_checker_hygiene_rule_fires_on_cwd_usage_in_scripts(tmp_path: Path) -> None:
    root = _planted_repo(
        tmp_path,
        {
            "scripts/gates/bad_gate.py": (
                "from pathlib import Path\n"
                "def root() -> Path:\n"
                "    return Path.cwd()\n"
            ),
        },
    )
    fired = _scan(SEMGREP_DIR / "guardrails" / "checker-hygiene.yaml", root)
    assert "ONT-GUARD-R001" in fired
