#!/usr/bin/env bash
# Runs every mechanical guardrail + planted-violation checker test + suite floor.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"

PY="$repo_root/.venv/bin/python"
[ -x "$PY" ] || PY="python3"

echo "==> 1. Pinned Semgrep full-tree scan"
"$repo_root/scripts/semgrep-pinned.sh" scan \
    --config .semgrep/core/ \
    --config .semgrep/guardrails/ \
    src/ontology_toolkit/ scripts/ --error --metrics=off

echo "==> 2. Ruff E9,F full-tree scan"
"$repo_root/.venv/bin/ruff" check src/ontology_toolkit scripts tests --config ruff.toml

echo "==> 3. Lizard cyclomatic complexity cap (ONT-COMP-R001, CCN <= 15)"
PYTHON="$PY" "$repo_root/scripts/gates/check_complexity.sh" --root "$repo_root"

echo "==> 4. Module size cap on all first-party modules (ONT-SIZE-R001, <= 200 lines)"
mapfile_py=$("$PY" - <<'PY'
from pathlib import Path
root = Path(__file__).resolve().parent if "__file__" in globals() else Path(".")
for folder in ("src/ontology_toolkit", "scripts"):
    for p in sorted(Path(folder).rglob("*.py")):
        if "tests" not in p.parts:
            print(p.as_posix())
PY
)
# shellcheck disable=SC2086
"$PY" "$repo_root/scripts/gates/check_module_size.py" --root "$repo_root" --new-files $mapfile_py

echo "==> 5. Transitive import-linter Airplane Test (ONT-CORE-R001)"
PYTHONPATH="$repo_root/src" "$repo_root/.venv/bin/lint-imports" "$repo_root/.importlinter"

echo "==> 6. Rule-ledger parity & exception expiries (ONT-LEDGER-R001, ONT-EXPIRY-R001)"
"$PY" "$repo_root/scripts/check_rule_ledger.py" --root "$repo_root"
"$PY" "$repo_root/scripts/gates/check_expiries.py" --root "$repo_root"

echo "==> 7. Guardrail planted-violation & anti-vacuity pytest suite (ONT-FLOOR-R001)"
log_file="$(mktemp)"
trap 'rm -f "$log_file"' EXIT
"$PY" -m pytest scripts/tests "$@" | tee "$log_file"
"$PY" "$repo_root/scripts/gates/assert_suite_floor.py" guardrails "$log_file"
